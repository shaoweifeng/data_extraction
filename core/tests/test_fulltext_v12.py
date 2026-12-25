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

TITLE='A prospective clinical study of targeted treatment in lung cancer'

class DocumentKindTests(SimpleTestCase):
    def test_fulltext_and_non_target_types(self):
        r={'title':TITLE,'doi':'10.1234/study'}
        self.assertEqual(document_kind(make_pdf(text=TITLE+' DOI:10.1234/study',pages=3),r),'fulltext')
        self.assertEqual(document_kind(make_pdf(text='Research Square 10.21203/rs.123\n'+TITLE,pages=3),r),'preprint')
        self.assertEqual(document_kind(make_pdf(text='Supplementary information\n'+TITLE,pages=3),r),'other_version')
        self.assertEqual(document_kind(make_pdf(text='Unrelated paper',pages=3),r),'unmatched')
        self.assertEqual(document_kind(make_pdf(text=TITLE,pages=3),dict(r,pages='S12')),'abstract')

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
