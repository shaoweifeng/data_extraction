"""Real-engine numerical checks, extraction provenance and project isolation."""
import copy
import io
import json
import math
import shutil
import tempfile
import zipfile
from pathlib import Path
from unittest import mock, skipUnless

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import TestCase, SimpleTestCase, override_settings
from rest_framework.test import APIClient

from core.models import Project
from core.fulltext.models import FulltextAsset
from core.research.analysis import prepare_analysis, execute_analysis, is_stale
from core.research.errors import ResearchError
from core.research.extraction import validate_data, save_effect, candidates, page_text
from core.research.models import LiteratureSearch, ExtractedEffect
from core.research.search import parse_pubmed, run_search
from core.research.tasks import analysis_task, search_task

XML = '''<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>123</PMID><Article>
<ArticleTitle>Trial <i>asthma</i></ArticleTitle><Abstract><AbstractText Label="RESULTS">RR 0.80 (95% CI 0.64–1.00)</AbstractText></Abstract>
<Journal><Title>Journal</Title><JournalIssue><PubDate><Year>2026</Year></PubDate></JournalIssue></Journal>
<AuthorList><Author><LastName>Smith</LastName><Initials>A</Initials></Author></AuthorList>
</Article></MedlineCitation><PubmedData><ArticleIdList><ArticleId IdType="doi">10.1000/trial</ArticleId></ArticleIdList></PubmedData></PubmedArticle></PubmedArticleSet>'''


def payload(study='A', **kwargs):
    result = dict(study_id=study, cohort_id=study, outcome='blood pressure', timepoint='12 weeks',
        contrast='treatment vs placebo', adjustment='unadjusted', effect_type='MD',
        data=dict(kind='estimate', estimate=2, ci_lower=0.04, ci_upper=3.96),
        source=dict(document='trial.pdf', location='page 3 Table 2', quote='Treatment mean difference 2, 95% CI 0.04 to 3.96'),
        status='confirmed', review_confirmed=True)
    result.update(kwargs)
    return result


class DataValidationTests(SimpleTestCase):
    def test_reject_nonfinite_boolean_and_wrong_intervals(self):
        for value in (True, float('nan'), float('inf'), 'bad', None):
            with self.subTest(value=value), self.assertRaises(ResearchError):
                validate_data('MD', dict(estimate=value, ci_lower=0, ci_upper=2))
        with self.assertRaises(ResearchError):
            validate_data('RR', dict(estimate=1, ci_lower=-1, ci_upper=2))
        with self.assertRaises(ResearchError):
            validate_data('MD', dict(estimate=1, ci_lower=1, ci_upper=2))

    def test_binary_counts_and_double_zero(self):
        for values in [(11, 10, 2, 10), (0, 10, 0, 10), (1.5, 10, 2, 10), (10, 10, 10, 10)]:
            with self.subTest(values=values), self.assertRaises(ResearchError):
                validate_data('RR', dict(kind='binary', **dict(zip(('events_t','total_t','events_c','total_c'), values))))
        self.assertEqual(validate_data('OR', dict(kind='binary', events_t=0, total_t=10, events_c=2, total_c=10))['events_t'], 0)

    def test_continuous_validation(self):
        data = dict(kind='continuous', mean_t=2, sd_t=1, n_t=20, mean_c=1, sd_c=1, n_c=20)
        self.assertEqual(validate_data('SMD', data)['n_t'], 20)
        with self.assertRaises(ResearchError):
            validate_data('MD', {**data, 'sd_c': 0})
        with self.assertRaises(ResearchError):
            validate_data('RR', data)

    def test_pubmed_parser_keeps_nested_text_and_provenance(self):
        row = parse_pubmed(XML)[0]
        self.assertEqual(row['title'], 'Trial asthma')
        self.assertEqual(row['doi'], '10.1000/trial')
        self.assertEqual(row['authors'], ['Smith A'])
        self.assertIn('RESULTS', row['abstract'])
        self.assertIn('<PubmedArticle>', row['raw']['xml'])


@override_settings(RESEARCH_LOCAL_EXECUTOR=False)
class ResearchTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('research-owner', password='test-pass')
        self.other = get_user_model().objects.create_user('research-other', password='test-pass')
        self.project = Project.objects.create(name='Research', owner=self.user)
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def effect(self, study='A', **kwargs):
        return save_effect(self.project, self.user, payload(study, **kwargs))

    def plan(self, rows, **kwargs):
        return prepare_analysis(self.project, self.user, dict(effect_ids=[r.pk for r in rows],
            model='FE', test='z', plan_confirmed=True, **kwargs))

    def test_confirmation_and_optimistic_version(self):
        with self.assertRaises(ResearchError):
            self.effect(review_confirmed=False)
        row = self.effect()
        with self.assertRaises(ResearchError):
            save_effect(self.project, self.user, payload(expected_version=0), row.pk)
        changed = save_effect(self.project, self.user, payload(expected_version=1, status='draft'), row.pk)
        self.assertEqual(changed.version, 2)
        self.assertEqual(changed.history[0]['snapshot']['status'], 'confirmed')

    def test_analysis_requires_consistent_independent_reviewed_rows(self):
        a = self.effect()
        for kwargs in ({'outcome':'different'}, {'cohort_id':'A'}, {'status':'draft'}, {'timepoint':'2 years'}, {'adjustment':'adjusted'}):
            b = self.effect('B', **kwargs)
            with self.subTest(kwargs=kwargs), self.assertRaises(ResearchError):
                self.plan([a, b])
            b.delete()
        with self.assertRaises(ResearchError):
            self.plan([a, a])

    def test_changed_input_marks_old_result_stale(self):
        a, b = self.effect(), self.effect('B')
        run = self.plan([a, b])
        self.assertFalse(is_stale(run))
        save_effect(self.project, self.user, payload(expected_version=1, status='excluded'), a.pk)
        self.assertTrue(is_stale(run))
        self.assertEqual(run.input_snapshot[0]['status'], 'confirmed')

    def test_cross_project_access_and_unauthenticated(self):
        row = self.effect()
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(f'/api/research/effects/{row.pk}/').status_code, 404)
        self.assertEqual(self.client.get('/api/research/effects/', {'project_id':self.project.pk}).status_code, 403)
        self.client.force_authenticate(None)
        self.assertIn(self.client.get('/api/research/effects/', {'project_id':self.project.pk}).status_code, (401,403))

    def test_api_rejects_bad_parameters(self):
        for body in ({'source':'bad','query':'asthma'}, {'source':'pubmed','query':'a'}, {'source':'pubmed','query':'asthma','limit':True}):
            self.assertEqual(self.client.post('/api/research/searches/', {'project_id':self.project.pk, **body}, format='json').status_code, 400)
        self.assertEqual(self.client.get('/api/research/effects/', {'project_id':self.project.pk,'page':999}).status_code, 400)

    @mock.patch('core.research.api.search_task.delay')
    def test_search_dispatch_and_active_guard(self, delay):
        response = self.client.post('/api/research/searches/', dict(project_id=self.project.pk,
            source='pubmed', query='asthma', limit=20), format='json')
        self.assertEqual(response.status_code, 202)
        delay.assert_called_once_with(response.data['id'])
        response = self.client.post('/api/research/searches/', dict(project_id=self.project.pk,
            source='pubmed', query='asthma'), format='json')
        self.assertEqual(response.status_code, 409)

    @mock.patch('core.research.api.search_task.delay', side_effect=ConnectionError)
    def test_broker_failure_not_left_pending(self, delay):
        response = self.client.post('/api/research/searches/', dict(project_id=self.project.pk,
            source='pubmed', query='asthma'), format='json')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(LiteratureSearch.objects.get().status, 'failed')

    @mock.patch('core.research.search.request')
    def test_pubmed_partial_and_failure_keep_received_records(self, get):
        run = LiteratureSearch.objects.create(project=self.project, created_by=self.user,
            source='pubmed', query='asthma', limit=1)
        search = mock.Mock(content=b'query', text='')
        search.json.return_value = {'esearchresult':{'count':'100','idlist':['123']}}
        full = mock.Mock(content=XML.encode(), text=XML)
        get.side_effect = [search, full]
        run_search(run)
        run.refresh_from_db()
        self.assertEqual(run.status, 'partial')
        self.assertEqual(run.retrieved, 1)
        self.assertFalse(run.provenance['complete'])
        self.assertEqual(len(run.provenance['responses']), 2)
        self.assertEqual(run.records.get().pmid, '123')
        response = self.client.get(f'/api/research/searches/{run.pk}/export/')
        self.assertIn(b'TY  - JOUR', response.content)
        response = self.client.post(f'/api/research/searches/{run.pk}/export/', {}, format='json')
        self.assertEqual(response.status_code, 400)

    @mock.patch('core.research.search.request')
    def test_europe_pmc_empty_and_request_failure(self, get):
        run = LiteratureSearch.objects.create(project=self.project, created_by=self.user,
            source='europe_pmc', query='not-existing', limit=10)
        empty = mock.Mock(content=b'{}')
        empty.json.return_value = {'hitCount':0,'resultList':{'result':[]}}
        get.return_value = empty
        run_search(run)
        self.assertEqual(run.status, 'completed')
        self.assertEqual(run.retrieved, 0)
        failed = LiteratureSearch.objects.create(project=self.project, created_by=self.user,
            source='pubmed', query='asthma', limit=10)
        get.side_effect = TimeoutError
        search_task(failed.pk)
        failed.refresh_from_db()
        self.assertEqual(failed.status, 'failed')

    def test_pdf_candidates_quote_binding_and_cross_project(self):
        import fitz
        import hashlib
        document = fitz.open()
        page = document.new_page()
        page.insert_text((70,70),'RR 0.80 (95% CI 0.64-1.00)')
        raw = document.tobytes()
        document.close()
        asset = FulltextAsset(project=self.project, sha256=hashlib.sha256(raw).hexdigest(),
            original_filename='trial.pdf', size_bytes=len(raw), status='ready')
        asset.raw_file.save('trial.pdf', ContentFile(raw), save=True)
        self.addCleanup(asset.raw_file.delete, save=False)
        found = candidates(asset,1)
        self.assertEqual(found['candidates'][0]['data']['estimate'], .8)
        source = {**found['candidates'][0]['source'], 'location':'page 1'}
        row = self.effect(effect_type='RR', data=found['candidates'][0]['data'], source=source)
        self.assertEqual(row.source['verification'], 'local_text_match')
        source['quote'] = 'fabricated number not in source'
        with self.assertRaises(ResearchError):
            self.effect(source=source)
        with self.assertRaises(ResearchError):
            page_text(asset,2)

    def test_csv_import_is_atomic_and_never_confirms(self):
        import csv
        from django.core.files.uploadedfile import SimpleUploadedFile
        data = payload()
        row = {k:v for k,v in data.items() if k not in ('data','source','status','review_confirmed')}
        row.update(data_kind='estimate', **{k:v for k,v in data['data'].items() if k != 'kind'})
        row.update({'source_'+k:v for k,v in data['source'].items()})
        def upload(rows):
            buffer=io.StringIO()
            writer=csv.DictWriter(buffer,fieldnames=list(row))
            writer.writeheader(); writer.writerows(rows)
            return self.client.post('/api/research/effects/csv/', {'project_id':self.project.pk,
                'file':SimpleUploadedFile('data.csv', buffer.getvalue().encode(),content_type='text/csv')},format='multipart')
        response=upload([row, {**row,'study_id':'B','estimate':'invalid'}])
        self.assertEqual(response.status_code,400)
        self.assertEqual(ExtractedEffect.objects.count(),0)
        response=upload([row])
        self.assertEqual(response.status_code,201,response.data)
        self.assertEqual(ExtractedEffect.objects.get().status,'draft')
        self.assertEqual(self.client.get('/api/research/effects/csv/').status_code,200)

    @mock.patch('core.research.api.search_task.delay')
    def test_failed_search_retry_creates_a_new_run(self, delay):
        old=LiteratureSearch.objects.create(project=self.project,created_by=self.user,
            source='pubmed',query='asthma',limit=5,status='failed')
        response=self.client.post(f'/api/research/searches/{old.pk}/retry/',{},format='json')
        self.assertEqual(response.status_code,202,response.data)
        self.assertNotEqual(response.data['id'],old.pk)
        self.assertEqual(response.data['query'],'asthma')
        again=self.client.post(f'/api/research/searches/{response.data["id"]}/retry/',{},format='json')
        self.assertEqual(again.status_code,409)

    def test_malformed_json_and_source_id_return_validation_error(self):
        response=self.client.post('/api/research/effects/',[],format='json')
        self.assertEqual(response.status_code,400)
        response=self.client.post('/api/research/effects/',{**payload(), 'project_id':self.project.pk,
            'source': {'asset_id':'not-a-number','quote':'long enough source quote'}},format='json')
        self.assertEqual(response.status_code,400)

    @skipUnless(shutil.which('Rscript'), 'R runtime not installed')
    def test_real_r_fixed_effect_matches_independent_arithmetic_and_download(self):
        a, b = self.effect(), self.effect('B', data=dict(kind='estimate', estimate=4, ci_lower=2.04, ci_upper=5.96))
        run = self.plan([a,b])
        analysis_task(run.pk)
        run.refresh_from_db()
        self.assertEqual(run.status, 'completed', run.error)
        # Each SE is 3.92/(2*z_.975); equal weights yield mean 3 and SE/sqrt(2).
        self.assertAlmostEqual(run.result['estimate'], 3, places=10)
        self.assertAlmostEqual(run.result['ci_lower'], 3 - 1.96/math.sqrt(2), places=8)
        self.assertAlmostEqual(sum(r['weight_percent'] for r in run.result['studies']), 100, places=8)
        self.assertEqual(run.result['k'],2)
        response = self.client.get(f'/api/research/analyses/{run.pk}/download/')
        archive = zipfile.ZipFile(io.BytesIO(response.content))
        self.assertEqual(json.loads(archive.read('manifest.json'))['input_sha256'],run.input_sha256)
        self.assertTrue(archive.read('forest.png').startswith(b'\x89PNG'))
        self.assertIn('pairwise.R',archive.namelist())

    @skipUnless(shutil.which('Rscript'), 'R runtime not installed')
    def test_real_binary_rr_and_zero_policy(self):
        raw = dict(kind='binary',events_t=10,total_t=100,events_c=20,total_c=100)
        rows = [self.effect(s,effect_type='RR',data=raw) for s in ('A','B','C')]
        run = self.plan(rows)
        result = execute_analysis(run)
        self.assertAlmostEqual(result['estimate'], .5, places=9)
        self.assertAlmostEqual(result['studies'][0]['vi'], 1/10-1/100+1/20-1/100, places=10)
        self.assertEqual(len(result['leave_one_out']),3)
        raw['events_t'] = 0
        row = save_effect(self.project,self.user,payload('A', effect_type='RR',data=raw,expected_version=1),rows[0].pk)
        failed = self.plan([row,*rows[1:]])
        with self.assertRaises(ResearchError):
            execute_analysis(failed)
        failed.config['zero_policy'] = 'half_only0'
        corrected = execute_analysis(failed)
        self.assertTrue(math.isfinite(corrected['estimate']))
