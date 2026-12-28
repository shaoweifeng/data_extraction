from unittest.mock import Mock, patch
from django.test import SimpleTestCase
from core.research.search import pubmed_batches, parse_pubmed
from core.research.errors import ResearchError

class AllSearchTests(SimpleTestCase):
    def test_uid_partitions_cover_more_than_ten_thousand_without_overlap(self):
        first = {'count':'12000', 'idlist':[]}
        def get(url, params):
            # One split into two disjoint ID ranges, both below API ceiling.
            lo,hi = map(int, params['term'].split('AND ')[-1].split('[uid]')[0].split(':'))
            ids = [str(i) for i in range(1,6001)] if lo==1 else [str(i) for i in range(6001,12001)]
            return Mock(json=lambda:{'esearchresult':{'count':'6000','idlist':ids}})
        batches=list(pubmed_batches(get,'asthma',first,True,0))
        ids=[i for batch in batches for i in batch]
        self.assertEqual(len(ids),12000)
        self.assertEqual(len(set(ids)),12000)
        self.assertTrue(all(len(batch)<=100 for batch in batches))

    def test_count_drift_is_not_silently_treated_as_complete(self):
        get=Mock(return_value=Mock(json=lambda:{'esearchresult':{'count':'5000','idlist':[]}}))
        with self.assertRaises(ResearchError): list(pubmed_batches(get,'test',{'count':'12000'},True,0))

    def test_incomplete_id_page_is_rejected(self):
        get=Mock(return_value=Mock(json=lambda:{'esearchresult':{'count':'2','idlist':['1']}}))
        with self.assertRaises(ResearchError): list(pubmed_batches(get,'test',{'count':'2','idlist':['1']},True,0))

    def test_books_are_not_omitted_from_pubmed_results(self):
        rows=parse_pubmed('<PubmedArticleSet><PubmedBookArticle><BookDocument><PMID>123</PMID><ArticleTitle>Book chapter</ArticleTitle><Book><BookTitle>Test book</BookTitle><PubDate><Year>2026</Year></PubDate></Book></BookDocument></PubmedBookArticle></PubmedArticleSet>')
        self.assertEqual(rows[0]['pmid'],'123')

from django.test import TestCase, override_settings
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from core.models import Project
from core.research.models import LiteratureSearch
from core.research.search import run_search

class AllSearchApiTests(TestCase):
    def setUp(self):
        self.user=get_user_model().objects.create_user('all-search-owner')
        self.project=Project.objects.create(name='All search',owner=self.user)
        self.client=APIClient();self.client.force_authenticate(self.user)

    @patch('core.executors.celery_tasks.execute_async_step.apply_async')
    def test_long_query_is_preserved_when_creating_and_reading_a_search(self,delay):
        delay.return_value.id='long-query-task'
        query=' OR '.join(f'"research synonym {i}"[tiab]' for i in range(500))
        response=self.client.post('/api/research/searches/',{'project_id':self.project.pk,'source':'pubmed',
            'query':query,'date_range':{'from':'2020-01-01'},'preview':True},format='json')
        self.assertEqual(response.status_code,202,response.data)
        row=LiteratureSearch.objects.get(pk=response.data['id'])
        self.assertGreater(len(row.query),10000)
        self.assertIn(query,row.query)
        self.assertEqual(row.strategy_snapshot['input_query'],query)
        fetched=self.client.get(f'/api/research/searches/{row.pk}/')
        self.assertEqual(fetched.data['query'],row.query)

    def test_network_failure_is_saved_and_returned_with_specific_reason(self):
        run=LiteratureSearch.objects.create(project=self.project,source='pubmed',query='asthma',limit=50)
        with patch('core.research.network.paced'),patch('core.research.network._open_pinned',side_effect=ConnectionRefusedError()):
            with self.assertRaises(ResearchError):run_search(run)
        run.refresh_from_db()
        self.assertEqual(run.status,'failed')
        self.assertIn('拒绝连接',run.error)
        response=self.client.get(f'/api/research/searches/{run.pk}/')
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.data['error'],run.error)

    @patch('core.executors.celery_tasks.execute_async_step.apply_async')
    def test_default_is_all_and_cancel_queued_job(self, delay):
        delay.return_value.id = 'test-search-delivery'
        response=self.client.post('/api/research/searches/',dict(project_id=self.project.pk,source='pubmed',query='asthma'),format='json')
        self.assertEqual(response.status_code,202)
        self.assertEqual(response.data['limit'],0)
        cancelled=self.client.post(f"/api/research/searches/{response.data['id']}/cancel/",{},format='json')
        self.assertEqual(cancelled.status_code,200)
        self.assertEqual(cancelled.data['status'],'cancelled')

    @patch('core.research.search.request')
    @patch('core.executors.celery_tasks.execute_async_step.apply_async')
    def test_preview_default_cap_and_binding_to_full_run(self, delay, request):
        delay.return_value.id = 'test-search-preview'
        endpoint = '/api/research/searches/'
        payload = dict(project_id=self.project.pk, source='europe_pmc', query='asthma')
        oversized = self.client.post(endpoint, {**payload, 'preview': True, 'limit': 201}, format='json')
        self.assertEqual(oversized.status_code, 400)
        response = self.client.post(endpoint, {**payload, 'preview': True}, format='json')
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.data['limit'], 50)
        run = LiteratureSearch.objects.get(pk=response.data['id'])
        request.return_value = Mock(content=b'{}', json=lambda: {
            'hitCount': 800, 'resultList': {'result': [
                {'source': 'MED', 'id': str(i), 'title': f'Record {i}'} for i in range(1, 51)
            ]}
        })
        run_search(run)
        run.refresh_from_db()
        self.assertEqual((run.status, run.total, run.retrieved), ('completed', 800, 50))
        self.assertEqual(run.provenance['purpose'], 'preview')
        self.assertFalse(run.provenance['complete'])
        self.assertEqual(self.client.get(f'{endpoint}{run.pk}/export/?export_format=nbib').status_code, 400)
        invalid = self.client.post(endpoint, {**payload, 'query': 'other', 'preview_id': run.pk}, format='json')
        self.assertEqual(invalid.status_code, 400)
        full = self.client.post(endpoint, {**payload, 'preview_id': run.pk}, format='json')
        self.assertEqual(full.status_code, 202)
        self.assertEqual(full.data['provenance']['preview_id'], run.pk)
        self.assertEqual(full.data['limit'], 0)

    @patch('core.research.search.request')
    def test_europe_pmc_all_paginates_beyond_two_hundred(self, request):
        run=LiteratureSearch.objects.create(project=self.project,source='europe_pmc',query='test',limit=0)
        def page(i,n):
            return Mock(content=b'{}',json=lambda:{'hitCount':205,'resultList':{'result':[{'source':'MED','id':str(k)} for k in range(i,i+n)]},'nextCursorMark':str(i+n)})
        request.side_effect=[page(1,100),page(101,100),page(201,5)]
        run_search(run)
        self.assertEqual(run.status,'completed')
        self.assertEqual(run.retrieved,205)
        self.assertEqual(run.records.count(),205)

    @patch('core.research.search.request')
    def test_upstream_failure_preserves_partial_progress(self, request):
        run=LiteratureSearch.objects.create(project=self.project,source='europe_pmc',query='test',limit=0)
        request.side_effect=[Mock(content=b'{}',json=lambda:{'hitCount':201,'resultList':{'result':[{'source':'MED','id':'1'}]},'nextCursorMark':'next'}),TimeoutError()]
        with self.assertRaises(TimeoutError):run_search(run)
        self.assertEqual(run.status,'partial')
        self.assertEqual(run.records.count(),1)
