"""Tolerate bounded quantity overflow without accepting malformed AI content."""
import json
from pathlib import Path
from unittest.mock import patch
from django.test import SimpleTestCase
from core.research.errors import ResearchError
from core.research.prompts import DEFAULTS, render_prompt
from core.research.strategy import parse_concept_suggestions, suggest


def group(**changes):
    return {'name':'成年人','definition':'成年人群相关研究','free_terms':['adult'],'mesh_candidates':['Adult'],**changes}


class SuggestionProtocolTests(SimpleTestCase):
    def parse(self, groups, **options):
        return parse_concept_suggestions(json.dumps({'groups':groups}),config={**DEFAULTS,'free_limit':15},**options)

    @patch('core.research.ai.call_ai')
    def test_task_486_original_response_is_rejected_without_repair_or_invented_definitions(self,call):
        raw=(Path(__file__).parent/'fixtures/research/task_486_concept_response.txt').read_text()
        call.return_value=(raw,{},'mock')
        parsed,end=json.JSONDecoder().raw_decode(raw)
        self.assertEqual(raw[end:],']}')
        with self.assertRaisesMessage(ResearchError,'JSON 格式无效'):
            suggest('可穿戴活动追踪器对成年人每日步数的影响')
        with self.assertRaisesMessage(ResearchError,'缺少非空 definition'):
            parse_concept_suggestions(json.dumps(parsed),config=dict(DEFAULTS))
        call.assert_called_once()

    def test_only_complete_json_is_accepted_and_extra_content_is_not_repaired(self):
        valid=json.dumps({'groups':[group()]})
        rows,warnings=parse_concept_suggestions(valid,config=dict(DEFAULTS))
        self.assertEqual(len(rows),1)
        self.assertEqual(warnings,[])
        for raw in (valid+']}',valid+'}}',valid+'{"groups":[]}',valid+'说明',valid+'[',valid[:-1],'{"groups":[{"name":"未完成'):
            with self.subTest(raw=raw),self.assertRaises(ResearchError):
                parse_concept_suggestions(raw,config=dict(DEFAULTS))

    def test_definitions_keep_model_or_user_scope_and_missing_definitions_fail(self):
        rows,warnings=self.parse([group(definition='  模型的具体范围  ')])
        self.assertEqual(rows[0]['definition'],'模型的具体范围')
        self.assertEqual(warnings,[])
        rows,warnings=self.parse([group(definition='模型改变的范围')],concept='成年人',definition='用户确认的范围')
        self.assertEqual(rows[0]['definition'],'用户确认的范围')
        for missing in ({}, {'definition':''}, {'definition':'   '}):
            item=group();item.pop('definition');item.update(missing)
            with self.assertRaisesMessage(ResearchError,'缺少非空 definition'):
                self.parse([item])

    def test_prompt_schema_matches_each_mode_and_is_the_actual_sent_prompt(self):
        for mode in ('concept','picos'):
            prompt=render_prompt('成年人运动研究',mode=mode)
            start=prompt.index('{"groups"')
            body,_=json.JSONDecoder().raw_decode(prompt[start:])
            self.assertEqual(set(body),{'groups'})
            item=body['groups'][0]
            self.assertEqual(set(item),{'name','definition','free_terms','mesh_candidates','annotation_zh'} | ({'role'} if mode=='picos' else set()))
            self.assertTrue(item['definition'])
            with patch('core.research.ai.call_ai',return_value=(json.dumps({'groups':[group(role='P')]}),{},'mock')) as call:
                suggest('成年人运动研究',mode=mode)
            self.assertEqual(call.call_args.args[0],prompt)

    @patch('core.research.ai.call_ai')
    def test_default_accepts_thirty_terms_without_cutting_at_fifteen(self,call):
        call.return_value=(json.dumps({'groups':[group(free_terms=[f'term {i}' for i in range(30)])]}),{},'mock')
        output=suggest('成年人运动研究')
        self.assertEqual(DEFAULTS['free_limit'],30)
        self.assertEqual(len(output['groups'][0]['terms']),30)
        self.assertNotIn('warnings',output)
        self.assertIn('每组 1–30 个自由词',call.call_args.args[0])

    def test_overflow_keeps_all_usable_groups_and_matching_annotations(self):
        free=[f'term {i}' for i in range(16)]
        mesh=[f'Mesh {i}' for i in range(6)]
        groups,warnings=self.parse([group(free_terms=free,mesh_candidates=mesh,
            annotation_zh={**{t:'注释' for t in free},**{t:'主题词注释' for t in mesh}}),group(name='结局')])
        self.assertEqual(len(groups),2)
        self.assertEqual([t['text'] for t in groups[0]['terms']],free[:15])
        self.assertEqual(groups[0]['mesh_candidates'],mesh[:5])
        self.assertEqual(set(groups[0]['annotation_zh']),set(free[:15]+mesh[:5]))
        self.assertEqual(len(warnings),2)
        self.assertIn('16 个自由词',warnings[0])
        self.assertIn('前 15 个',warnings[0])

    def test_group_overflow_is_bounded_and_mesh_zero_is_supported(self):
        rows,warnings=self.parse([group(name=f'概念{i}') for i in range(13)])
        self.assertEqual(len(rows),12)
        self.assertEqual(rows[-1]['name'],'概念11')
        self.assertIn('前 12 组',warnings[0])
        rows,warnings=parse_concept_suggestions(json.dumps({'groups':[group()]}),config={**DEFAULTS,'mesh_limit':0})
        self.assertEqual(rows[0]['mesh_candidates'],[])
        self.assertIn('前 0 个',warnings[0])

    def test_normal_picos_and_single_group_overflow_keep_identity(self):
        rows,warnings=self.parse([group(role='P')],mode='picos')
        self.assertEqual(rows[0]['role'],'P')
        self.assertEqual(warnings,[])
        rows,warnings=self.parse([group(free_terms=[f'term{i}' for i in range(16)])],concept='指定概念')
        self.assertEqual(rows[0]['name'],'指定概念')
        self.assertEqual(len(rows[0]['terms']),15)
        self.assertTrue(warnings)

    def test_invalid_json_shape_fields_and_role_have_specific_reasons(self):
        cases=[('',{},'未返回文本'),('{',{},'JSON 格式无效'),('[]',{},'顶层'),
            ('{}',{},'groups'),(json.dumps({'groups':[None]}),{},'第 1 组应为对象'),
            (json.dumps({'groups':[group(free_terms=[])]}),{},'free_terms 必须是非空数组'),
            (json.dumps({'groups':[group(mesh_candidates='Adult')]}),{},'mesh_candidates 必须是数组'),
            (json.dumps({'groups':[group(free_terms=[None])]}),{},'free_terms 第 1 项'),
            (json.dumps({'groups':[group(name=None)]}),{},'name 无效'),
            (json.dumps({'groups':[group(definition=[])]}),{},'definition 必须是文本'),
            (json.dumps({'groups':[group(role='S')]}),{'mode':'picos'},'role 缺失或无效'),
            (json.dumps({'groups':[group(),group()]}),{'concept':'指定概念'},'单概念扩词应返回 1 组')]
        for raw,options,reason in cases:
            with self.subTest(reason=reason),self.assertRaises(ResearchError) as caught:
                parse_concept_suggestions(raw,config=dict(DEFAULTS),**options)
            self.assertEqual(caught.exception.code,'search_protocol_invalid')
            self.assertIn(reason,str(caught.exception))

    @patch('core.research.ai.call_ai')
    def test_debug_and_public_errors_report_same_reason(self,call):
        call.return_value=('{}',{},'mock')
        debug=suggest('测试研究主题',debug=True)
        self.assertIn('groups',debug['parse_error'])
        self.assertEqual(debug['raw_output'],'{}')
        with self.assertRaises(ResearchError) as caught:suggest('测试研究主题')
        self.assertEqual(str(caught.exception),debug['parse_error'])

    @patch('core.executors.ai_providers.openai_compatible.requests.post')
    def test_provider_reports_stop_reason_and_output_ceiling_for_all_five_vendors(self,post):
        from core.executors.ai_providers.openai_compatible import OpenAICompatibleProvider
        for vendor in ('deepseek','doubao','qwen','glm','kimi'):
            for reason in ('stop','length'):
                with self.subTest(vendor=vendor,reason=reason):
                    post.return_value=type('Reply',(),{'status_code':200,'headers':{},'json':lambda _: {
                        'choices':[{'message':{'content':'{"groups":[]}'},'finish_reason':reason}],
                        'usage':{'prompt_tokens':10,'completion_tokens':8,'total_tokens':18}}})()
                    provider=OpenAICompatibleProvider({'id':'test-model','model':'test-model','provider':vendor,
                        'api_url':'https://example.invalid/v1','api_key':'test-only','max_output_tokens':32768,
                        'capture_finish_reason':True,'response_format':{'type':'json_object'}})
                    _,usage=provider.generate_text('test')
                    self.assertEqual(post.call_args.kwargs['json']['max_tokens'],32768)
                    self.assertEqual(post.call_args.kwargs['json']['response_format'],{'type':'json_object'})
                    self.assertEqual(usage['finish_reason'],reason)
