import copy
import json
from unittest.mock import patch, Mock
import requests
from django.test import SimpleTestCase, TestCase
from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework.test import APIClient
from core.models import Project
from core.research.strategy import compile_strategy, mesh_lookup, suggest, preview
from core.research.errors import ResearchError


def draft():
    return {'topic': '运动与认知', 'groups': [
        {'name': '运动', 'enabled': True, 'terms': [{'text': 'Exercise', 'field': 'Mesh'}, {'text': 'exercise', 'field': 'tiab'}]},
        {'name': '认知', 'enabled': True, 'terms': [{'text': 'cognition', 'field': 'tiab'}]}],
        'operator': 'AND', 'study_types': []}


class StrategyTests(SimpleTestCase):
    def test_mesh_optional_and_filters_last(self):
        d = draft()
        base = compile_strategy(d)['query']
        self.assertEqual(base, '("Exercise"[Mesh] OR "exercise"[tiab]) AND ("cognition"[tiab])')
        d['study_types'] = ['rct', 'cohort']
        result = compile_strategy(d)
        self.assertTrue(result['query'].startswith('(' + base + ') AND ('))
        self.assertEqual(result['base_query'], base)

    def test_custom_and_multiple_study_types_preserve_grouped_or_logic(self):
        data = draft()
        data['study_types'] = ['cohort', 'custom_retrospective']
        data['custom_study_types'] = {'custom_retrospective': {'label':'回顾性研究', 'terms':[
            {'text':'retrospective', 'field':'tiab'}, {'text':'Retrospective Studies', 'field':'Mesh'}]}}
        result = compile_strategy(data)
        self.assertIn(') AND (("Cohort Studies"[Mesh] OR cohort[tiab] OR longitudinal[tiab]) OR ("retrospective"[tiab] OR "Retrospective Studies"[Mesh]))', result['query'])
        self.assertEqual(result['custom_study_types'], data['custom_study_types'])
        data['study_operator']='NOT'
        self.assertIn(') NOT (', compile_strategy(data)['query'])
        data['study_candidates']={'custom_retrospective':['"retrospective"[tiab]']}
        self.assertNotIn('"Retrospective Studies"[Mesh]', compile_strategy(data)['query'])
        data['custom_study_types']['custom_retrospective']['terms'][0]['text']='bad" OR all[sb]'
        with self.assertRaises(ResearchError): compile_strategy(data)

    def test_group_field_applies_to_all_free_terms_and_keeps_mesh_evidence(self):
        data = draft()
        group = data['groups'][0]
        group['free_field'] = 'ot'
        uri = 'https://id.nlm.nih.gov/mesh/D015444'
        group['terms'][0]['mesh_uri'] = uri
        group['terms'].append({'text': 'physical activity', 'field': 'ti'})
        compiled = compile_strategy(data)
        self.assertEqual(compiled['groups'][0]['free_field'], 'ot')
        self.assertEqual(compiled['groups'][0]['terms'][0]['mesh_uri'], uri)
        self.assertIn('"Exercise"[Mesh] OR "exercise"[ot] OR "physical activity"[ot]', compiled['query'])
        self.assertEqual(compile_strategy(compiled)['query'], compiled['query'])

    def test_group_date_field_serializes_valid_range_and_rejects_ordinary_words(self):
        data = draft()
        data['groups'][1].update(free_field='dp', terms=[{'text': '2020/01:2024/12', 'field': 'tiab'}])
        self.assertIn('2020/01:2024/12[dp]', compile_strategy(data)['query'])
        data['groups'][1]['terms'][0]['text'] = 'cognition'
        with self.assertRaises(ResearchError):
            compile_strategy(data)

    def test_disabled_empty_group_allowed_and_dedup(self):
        d = draft()
        d['groups'].append({'name': '结局', 'enabled': False, 'terms': []})
        d['groups'][0]['terms'].append({'text': 'EXERCISE', 'field': 'Mesh'})
        self.assertEqual(compile_strategy(d)['query'], compile_strategy(draft())['query'])

    def test_reject_invalid_shape_and_query_injection(self):
        for change in ({'groups': []}, {'groups': [None]}, {'study_types': [{}]}, {'operator': 'NOT'}, {'topic': []}):
            with self.subTest(change=change), self.assertRaises(ResearchError):
                compile_strategy({**draft(), **change})
        for text in ['x" OR all[sb]', 'x\nAND y', '', 'x(foo)']:
            d = draft(); d['groups'][0]['terms'][0]['text'] = text
            with self.assertRaises(ResearchError): compile_strategy(d)

    @patch('core.research.network.bounded_get')
    def test_mesh_official_only_and_failure(self, get):
        cache.clear()
        get.return_value = Mock(json=lambda: [{'label': 'Exercise', 'resource': 'http://id.nlm.nih.gov/mesh/D015444'},
            {'label': 'fake', 'resource': 'https://example.com/D123'}])
        self.assertEqual(len(mesh_lookup('Exercise')), 1)
        get.side_effect = requests.Timeout()
        with self.assertRaises(ResearchError): mesh_lookup('other')

    @patch('core.research.ai.call_ai')
    def test_ai_proposes_free_terms_and_unverified_mesh(self, factory):
        factory.return_value = (json.dumps({'groups': [{'name': '运动', 'definition': '运动干预相关研究', 'free_terms': ['exercise'], 'mesh_candidates': ['Exercise']}]}), {}, 'mock')
        result = suggest('运动与认知')
        self.assertEqual(result['groups'][0]['terms'], [{'text': 'exercise', 'field': 'tiab'}])
        self.assertEqual(result['groups'][0]['mesh_candidates'], ['Exercise'])
        factory.side_effect = ResearchError('AI 不可用。', status=503)
        with self.assertRaises(ResearchError): suggest('运动与认知')

    @patch('core.research.strategy.request')
    def test_preview_preserves_upstream_error_without_inventing_count(self, request):
        request.return_value = Mock(json=lambda: {'esearchresult': {'error': 'Invalid field'}})
        result = preview('"test"[invalid]')
        self.assertIsNone(result['count'])
        self.assertEqual(result['errors'], {'message': 'Invalid field'})

    @patch('core.research.strategy.request')
    def test_preview_exposes_pubmed_warnings(self, request):
        request.return_value.json.return_value = {'esearchresult': {'count': '0', 'warninglist': {'phrasesignored': ['test']}, 'errorlist': {'phrasesnotfound': ['bad']}}}
        result = preview('test')
        self.assertEqual(result['count'], 0)
        self.assertTrue(result['warnings'])
        self.assertTrue(result['errors'])


class StrategyApiTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('strategy-owner')
        self.other = get_user_model().objects.create_user('strategy-other')
        self.project = Project.objects.create(name='Strategy', owner=self.user)
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_version_roundtrip_and_access_isolation(self):
        payload = dict(draft(), project_id=self.project.pk)
        self.assertEqual(self.client.post('/api/research/strategies/', payload, format='json').status_code, 201)
        payload['topic'] = '第二版'
        self.assertEqual(self.client.post('/api/research/strategies/', payload, format='json').status_code, 201)
        response = self.client.get('/api/research/strategies/', {'project_id': self.project.pk})
        self.assertEqual(len(response.data['versions']), 2)
        self.assertEqual(response.data['versions'][0]['snapshot']['topic'], '第二版')
        self.client.force_authenticate(self.other)
        self.assertIn(self.client.get('/api/research/strategies/', {'project_id': self.project.pk}).status_code, (403, 404))
        self.assertIn(self.client.post('/api/research/strategies/suggest/', payload, format='json').status_code, (403, 404))

    def test_anonymous_denied(self):
        self.client.force_authenticate(None)
        self.assertIn(self.client.get('/api/research/strategies/', {'project_id': self.project.pk}).status_code, (401, 403))


class MeshCandidateTests(SimpleTestCase):
    @patch('core.research.strategy.mesh_lookup')
    def test_only_exact_official_label_is_loaded(self, lookup):
        from core.research.strategy import verify_mesh_candidates
        lookup.return_value = [{'text': 'Aged', 'uri': 'http://id.nlm.nih.gov/mesh/D000368'},
            {'text': 'Aged, 80 and over', 'uri': 'http://id.nlm.nih.gov/mesh/D000369'}]
        rows = verify_mesh_candidates(['aged', 'older adults', 'aged'])
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['status'], 'matched')
        self.assertEqual(rows[0]['match']['text'], 'Aged')
        self.assertEqual(rows[1]['status'], 'unmatched')

    @patch('core.research.strategy.mesh_lookup')
    def test_outage_does_not_mark_candidate_as_verified(self, lookup):
        from core.research.strategy import verify_mesh_candidates
        lookup.side_effect = ResearchError('unavailable')
        rows = verify_mesh_candidates(['Aged'])
        self.assertEqual(rows[0]['status'], 'unavailable')
        self.assertIsNone(rows[0]['match'])
        with self.assertRaises(ResearchError): verify_mesh_candidates('Aged')


class BooleanLogicTests(SimpleTestCase):
    def test_mixed_logic_and_exclusion_are_parenthesized(self):
        d = draft()
        d['groups'].append({'name': '第三组', 'terms': [{'text': 'memory', 'field': 'tiab'}]})
        d['expression'] = 'G1 AND (G2 OR G3)'
        result = compile_strategy(d)
        self.assertEqual(result['base_query'], '(("Exercise"[Mesh] OR "exercise"[tiab]) AND (("cognition"[tiab]) OR ("memory"[tiab])))')
        d['expression'] = 'G1 NOT G2 OR G3'
        self.assertIn(' NOT ', compile_strategy(d)['query'])
        self.assertEqual(compile_strategy(d)['expression'], d['expression'])

    def test_invalid_references_and_injection_are_rejected(self):
        for expression in ['G1 AND', 'G1 G2', '(G1 AND G2', 'G1 AND G3', 'G1', 'NOT G1', 'G1 AND G2[tiab]', 'G1 OR all[sb]', 'G1 AND G2)']:
            with self.subTest(expression=expression), self.assertRaises(ResearchError):
                compile_strategy({**draft(), 'expression': expression})
        d = draft(); d['groups'][1]['enabled'] = False; d['expression'] = 'G1 AND G2'
        with self.assertRaises(ResearchError): compile_strategy(d)


class SingleConceptTests(SimpleTestCase):
    @patch('core.research.ai.call_ai')
    def test_one_concept_without_whole_topic_and_no_implicit_verification(self, factory):
        factory.return_value = (json.dumps({'groups': [{'name': 'different label', 'definition':'认知功能及其领域', 'free_terms': ['cognition','cognitive function'], 'mesh_candidates': ['Cognition']}]}), {}, 'mock')
        result = suggest('', concept='认知功能')
        self.assertEqual(len(result['groups']),1)
        self.assertEqual(result['groups'][0]['name'],'认知功能')
        self.assertEqual(result['groups'][0]['terms'][0]['field'],'tiab')
        self.assertEqual(result['groups'][0]['mesh_candidates'],['Cognition'])
        self.assertEqual(result['prompt_version'],'concept-group-v3')
        self.assertIn('指定概念', factory.call_args[0][0])
        with self.assertRaises(ResearchError): suggest('', concept='')

    @patch('core.research.ai.call_ai')
    def test_multi_concept_model_response_rejected_for_single_group(self, factory):
        item={'name':'Test','free_terms':['test'],'mesh_candidates':[]}
        factory.return_value=(json.dumps({'groups':[item,item]}),{},'mock')
        with self.assertRaises(ResearchError): suggest('主题示例',concept='单个概念')

    def test_unverified_candidates_survive_save_and_restore(self):
        d=draft();d['groups'][0]['mesh_candidates']=['Exercise']
        compiled=compile_strategy(d)
        self.assertEqual(compiled['groups'][0]['mesh_candidates'],['Exercise'])
        self.assertEqual(compile_strategy(compiled)['query'],compiled['query'])


class SingleConceptApiTests(StrategyApiTests):
    @patch('core.research.ai.execute_ai', return_value={'call_id': 1, 'task_id': 2, 'status': 'pending'})
    @patch('core.research.strategy.suggest')
    def test_group_generation_is_project_scoped(self, suggest_mock, metered):
        data={'project_id':self.project.pk,'topic':'示例主题','concept':'认知功能'}
        response=self.client.post('/api/research/strategies/suggest-group/',data,format='json')
        self.assertEqual(response.status_code,202)
        self.assertEqual(metered.call_args.kwargs['operation_snapshot']['payload']['concept'], '认知功能')
        suggest_mock.assert_not_called()
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.post('/api/research/strategies/suggest-group/',data,format='json').status_code,403)
        self.assertEqual(metered.call_count,1)
