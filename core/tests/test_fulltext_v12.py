"""Production v1.2 adapter contracts; third-party HTTP is mocked in unit tests."""
import threading
from pathlib import Path
from unittest.mock import patch
from django.test import SimpleTestCase, override_settings
from core.tests.test_qa_fulltext import make_pdf
from core.tests.test_shared_fulltext import SharedFulltextFixture
from core.tests.test_screening_imports import ris_file
from core.rescreening.services.imports import start_import
from core.rescreening.services.processing import process_import
from core.rescreening.models import RescreenReference
from core.models import Task
from core.rescreening.services.fulltext_lookup import start_lookup
from core.fulltext.v12.engine import document_kind
from core.rescreening.services.fulltext_fetch import process_lookup
from core.fulltext.network import NetworkBudget, SharedNetworkBudget, fetch_to
from core.fulltext.errors import FulltextError

TITLE='A prospective clinical study of targeted treatment in lung cancer'

class DocumentKindTests(SimpleTestCase):
    def test_fulltext_and_non_target_types(self):
        r={'title':TITLE,'doi':'10.1234/study'}
        self.assertEqual(document_kind(make_pdf(text=TITLE+' DOI:10.1234/study',pages=3),r),'fulltext')
        self.assertEqual(document_kind(make_pdf(text='Research Square 10.21203/rs.123\n'+TITLE,pages=3),r),'preprint')
        self.assertEqual(document_kind(make_pdf(text='Supplementary information\n'+TITLE,pages=3),r),'other_version')
        self.assertEqual(document_kind(make_pdf(text='Unrelated paper',pages=3),r),'unmatched')
        self.assertEqual(document_kind(make_pdf(text=TITLE,pages=3),dict(r,pages='S12')),'abstract')


class SharedBudgetTests(SimpleTestCase):
    def test_parallel_reads_cannot_multiply_the_batch_byte_limit(self):
        import io,time
        from concurrent.futures import ThreadPoolExecutor
        shared=SharedNetworkBudget(300,10)
        barrier=threading.Barrier(3)
        class Response(io.BytesIO):
            def read(self, amount):
                time.sleep(.001)
                return super().read(amount)
        def read_document(_):
            budget=NetworkBudget(100,10,1,1,0,shared=shared)
            response=Response(b'abcdefgh')
            barrier.wait(timeout=3)
            total=0
            while True:
                try: chunk=budget.read(response,3)
                except FulltextError as exc:
                    self.assertEqual(exc.code,'download_budget_exceeded');break
                if not chunk:break
                total+=len(chunk)
            return total
        with ThreadPoolExecutor(max_workers=3) as pool:
            received=sum(pool.map(read_document,range(3)))
        self.assertEqual((received,shared.received,shared.reserved),(10,10,0))

    def test_large_pdf_and_more_than_two_requests_share_real_usage(self):
        import io
        from types import SimpleNamespace
        shared=SharedNetworkBudget(5000,200*1024**2)
        budget=NetworkBudget(100,200*1024**2,1,5,0,shared=shared)
        body=b'%PDF-'+b'x'*(5*1024**2)
        class Response(io.BytesIO):
            status=200
            def getheader(self,name,default=None):
                return {'Content-Length':str(len(body)),'Content-Type':'application/pdf'}.get(name,default)
        def opening(*args,**kwargs):
            return SimpleNamespace(sock=None,close=lambda:None),Response(body)
        with patch('core.fulltext.network._open_pinned',side_effect=opening):
            for i in range(3):
                result=fetch_to('https://example.org/fulltext.pdf',io.BytesIO(),budget=budget,max_bytes=50*1024**2,pdf=True)
                self.assertEqual(result['size'],len(body))
        self.assertEqual((budget.requests,shared.requests),(3,3))
        self.assertEqual(shared.received,3*len(body))

    def test_incomplete_reads_are_counted_and_unused_reservations_returned(self):
        import http.client
        shared=SharedNetworkBudget(100,10)
        budget=NetworkBudget(100,10,1,5,0,shared=shared)
        class Response:
            def read(self,amount):raise http.client.IncompleteRead(b'abc',5)
        with self.assertRaises(http.client.IncompleteRead):budget.read(Response(),8)
        self.assertEqual((shared.received,shared.reserved),(3,0))

@override_settings(FULLTEXT_LOOKUP_ENGINE='v12', FULLTEXT_REQUIRE_DOWNLOAD_LICENSE=False)
class V12PipelineTests(SharedFulltextFixture):
    def setUp(self):
        super().setUp()
        batch=start_import(project=self.project,user=self.user,idempotency_key='v12-test',uploads=[ris_file()])
        process_import(batch.pk)
        Task.objects.filter(pk=batch.task_id).update(status='completed')
        self.ref=RescreenReference.objects.get()
        self.ref.doi='10.1234/study';self.ref.save(update_fields=['doi'])

    def start(self,**kwargs):
        return start_lookup(project=self.project,user=self.user,ids=[self.ref.pk],idempotency_key='v12',**kwargs)

    @override_settings(FULLTEXT_LOOKUP_MAX_REQUESTS=100,FULLTEXT_LOOKUP_MAX_BYTES=200*1024**2)
    def test_fifty_references_keep_independent_fallback_requests_and_shared_bytes(self):
        import copy
        for i in range(49):
            row=copy.copy(self.ref);row.pk=None;row.source_key=f'v12-batch-{i}';row.save(force_insert=True)
        ids=list(RescreenReference.objects.values_list('pk',flat=True))
        job=start_lookup(project=self.project,user=self.user,ids=ids,mode='online',download=True,
                         auto_bind=True,idempotency_key='batch-50')
        self.assertEqual(job.settings_snapshot['max_requests'],5000)
        # Simulate a queued job from the previous release.
        job.settings_snapshot.pop('record_max_requests')
        job.settings_snapshot['max_requests']=100
        job.save(update_fields=['settings_snapshot'])
        seen=[]
        def acquire(record,snapshot,folder,stop,email):
            seen.append(snapshot)
            return {'files':[], 'requests':3,'bytes':100,'notes':[]}
        with patch('core.fulltext.v12.engine.acquire',side_effect=acquire),patch('core.rescreening.services.fulltext_fetch.local_candidates',return_value=[]):
            process_lookup(job.pk)
        job.refresh_from_db()
        self.assertEqual(job.processed_count,50)
        self.assertEqual(job.request_count,150)
        self.assertTrue(all(s['max_requests']==100 and s['max_bytes']==200*1024**2 for s in seen))
        self.assertEqual(len({id(s['_shared_budget']) for s in seen}),1)

    def test_adapter_download_is_processed_and_bound(self):
        main=threading.get_ident();worker=[]
        def acquire(record,snapshot,folder,stop,email):
            worker.append(threading.get_ident())
            p=Path(folder)/'verified.pdf';p.write_bytes(make_pdf(text='DOI: 10.1234/study methods results',pages=3))
            return {'files':[{'url':'https://source.example/main.pdf','source':'PMC official cloud main pdf_url',
                'path':str(p),'kind':'fulltext','identifier_verified':True}], 'requests':3,'bytes':p.stat().st_size,'notes':[]}
        job=self.start(mode='online',download=True,auto_bind=True)
        with patch('core.fulltext.v12.engine.acquire',side_effect=acquire):
            process_lookup(job.pk)
        job.refresh_from_db();self.ref.refresh_from_db()
        self.assertEqual(job.status,'completed')
        self.assertTrue(worker and all(i!=main for i in worker))
        self.assertEqual(self.ref.current_binding.asset.status,'ready')
        self.assertEqual(job.request_count,3)
        self.assertEqual(job.items.get().candidates.get().source,'v12')

    def test_cancelled_lookup_accounts_for_inflight_network(self):
        from core.fulltext.errors import FulltextError
        def acquire(record,snapshot,folder,stop,email):
            stop.wait(2)
            return {'files':[], 'requests':2,'bytes':123,'notes':[]}
        job=self.start(mode='online',download=True,auto_bind=True)
        with patch('core.fulltext.v12.engine.acquire',side_effect=acquire):
            with self.assertRaises(FulltextError):
                process_lookup(job.pk,check_stop=lambda:True)
        job.refresh_from_db()
        self.assertEqual(job.status,'cancelled')
        self.assertEqual((job.request_count,job.received_bytes),(2,123))

    def test_preprint_is_ready_but_not_automatically_bound(self):
        def acquire(record,snapshot,folder,stop,email):
            p=Path(folder)/'preprint.pdf';p.write_bytes(make_pdf(text='DOI: 10.1234/study preprint',pages=3))
            return {'files':[{'url':'https://source.example/preprint.pdf','source':'OpenAlex',
                'path':str(p),'kind':'preprint','identifier_verified':True}], 'requests':1,'bytes':p.stat().st_size,'notes':[]}
        job=self.start(mode='online',download=True,auto_bind=True)
        with patch('core.fulltext.v12.engine.acquire',side_effect=acquire):
            process_lookup(job.pk)
        self.ref.refresh_from_db()
        self.assertIsNone(self.ref.current_binding_id)
        self.assertEqual(job.items.get().candidates.get().asset.status,'ready')
