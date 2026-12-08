"""A real persistence/export chain; only upstream HTTP and model responses are mocked."""
import copy
import io
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET

import requests
from django.test import override_settings
from openpyxl import load_workbook

from core.bibliography import bibliography_snapshot, bibliography_fields
from core.executors.celery_tasks import execute_async_step
from core.models import DataFile, ManualReview, QAReference, Task
from core.research.models import LiteratureSearch
from core.research.tasks import search_task
from core.research.handoff import source_records_for_group
from core.screening.models import ReferenceImportBatch, ScreeningReference
from core.screening.services.dedup_service import create_dedup_run, build_dedup_run, complete_dedup_run
from core.screening.services.screening_run_service import (
    prepare_screening_run, next_result_batch, persist_result_batch, complete_screening_run)
from core.rescreening.models import RescreenReference, QASourceBibliographySnapshot
from core.rescreening.services.source import source_preview
from core.rescreening.services.imports import start_import
from core.rescreening.services.processing import process_import
from core.rescreening.services.fulltext_binding import bind_fulltext
from core.rescreening.services.workspace import reference_query, save_review, workspace_state
from core.rescreening.services.ai_runs import start_run
from core.rescreening.services.ai_execution import process_run
from core.rescreening.services.qa_handoff import preview, handoff
from core.rescreening.services.exports import start_export, process_export, fingerprint
from core.quality.executors.qa_eval import QAEvalHandler
from core.quality.services.review_service import batch_confirm
from core.quality.exporters.excel import export_qa_excel
from core.services.ai_models_config import get_model_config
from core.ai.usage_schema import normalize_provider_usage
from core.services.credit_ledger_service import grant_batch_credits
from core.tests.test_shared_fulltext import SharedFulltextFixture
from core.tests.test_search_metadata import PUBMED_XML, BOOK_XML, EUROPE_RECORD
from core.tests.test_qa_evidence_orchestrator_v2 import validated_result

MODEL = 'deepseek-v4-flash'


def http_response(body):
    response = requests.Response()
    response.status_code, response.encoding = 200, 'utf-8'
    response._content = (json.dumps(body, ensure_ascii=False) if isinstance(body, dict) else body).encode()
    return response


@override_settings(MODEL_WEIGHTED_BILLING_ENABLED=True, CREDIT_BATCH_LEDGER_ENABLED=True,
                   BILLING_RESERVATION_ENABLED=True, MODEL_WEIGHTED_BILLING_ALLOW_DRAFT=False,
                   QA_EVIDENCE_RETRIEVAL_ENABLED=True, QA_EVIDENCE_ROLLOUT_MODE='all')
class SearchDeliveryTests(SharedFulltextFixture):
    def setUp(self):
        super().setUp()
        override = override_settings(SCREENING_IMPORT_UPLOAD_ROOT=self.root/'search-imports')
        override.enable(); self.addCleanup(override.disable)
        grant_batch_credits(self.user, 100000, batch_type='manual', batch_key='delivery-test-funds')

    def search(self, source, query, **changes):
        with patch('core.executors.celery_tasks.execute_async_step.apply_async', return_value=SimpleNamespace(id='offline-search')):
            response = self.client.post('/api/research/searches/',
                {'project_id':self.project.pk, 'source':source, 'query':query, 'limit':0, **changes}, format='json')
        self.assertEqual(response.status_code, 202, response.data)
        def request(_session, url, _params):
            if 'esearch' in url: return http_response({'esearchresult':{'count':'2','idlist':['12345','67890']}})
            if 'efetch' in url: return http_response(PUBMED_XML.removesuffix('</PubmedArticleSet>') + BOOK_XML.split('>',1)[1])
            return http_response({'hitCount':1,'resultList':{'result':[copy.deepcopy(EUROPE_RECORD)]}})
        with patch('core.research.search.request', side_effect=request):
            execute_async_step.run(response.data['task_id'], 'literature_search', self.project.pk)
        run = LiteratureSearch.objects.get(pk=response.data['id'])
        self.assertEqual(run.status,'completed',run.error)
        self.assertTrue(run.provenance['responses'])
        return run

    def import_search(self, run):
        with patch('core.executors.celery_tasks.execute_async_step.delay', return_value=SimpleNamespace(id='offline-parse')):
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(f'/api/research/searches/{run.pk}/export/',{},format='json')
        self.assertEqual(response.status_code,202,response.data)
        batch = ReferenceImportBatch.objects.get(pk=response.data['batch_id'])
        self.assertTrue(execute_async_step.run(batch.task_id,'parse',self.project.pk))
        batch.refresh_from_db(); self.assertEqual(batch.status,'completed')
        repeated = self.client.post(f'/api/research/searches/{run.pk}/export/',{},format='json')
        self.assertEqual(repeated.data['batch_id'],batch.pk)
        self.assertEqual(repeated.status_code,200)
        return batch

    def initial_screening(self):
        step = self.project.stages.get(stage_key='SCREEN_1').steps.get(step_key='ai_screen')
        task = Task.objects.create(project=self.project,created_by=self.user,task_type='ai_screen',
            stage=step.stage,step=step,status='running')
        run,_ = prepare_screening_run(project=self.project,task=task,criteria=['排除动物研究'],model_ids=[MODEL],config={})
        rows = next_result_batch(run,10)
        self.assertEqual(len(rows),2)
        persist_result_batch(rows,[{'decision':'excluded' if row.reference.pmid=='67890' else 'included',
            'extracted_fields':{'design':'RCT'},'exclusion_reason':'测试模型输出'} for row in rows])
        run,_ = complete_screening_run(run.pk,task=task,model_ids=[MODEL])
        book = ScreeningReference.objects.get(pmid='67890')
        ManualReview.objects.create(project=self.project,step=step.stage.steps.get(step_key='review'),screening_run=run,reference=book,decision='included',
            is_override=True,reason='人工核对后纳入')
        Task.objects.filter(pk=task.pk).update(status='completed')
        type(step).objects.filter(pk=step.pk).update(status='completed')
        export_step = step.stage.steps.get(step_key='export')
        job = Task.objects.create(project=self.project,created_by=self.user,task_type='export',
            stage=step.stage,step=export_step,config={'export_type':'all'})
        self.assertTrue(execute_async_step.run(job.pk,'export',self.project.pk))
        outputs = DataFile.objects.filter(project=self.project,data_category='output',step=export_step)
        self.assertEqual(set(outputs.values_list('file_type',flat=True)),{'xlsx','ris','xml'})
        from core.screening.parsers import parse_xml
        parsed = list(parse_xml(outputs.get(file_type='xml').file.path))
        self.assertEqual({row['pmid'] for row in parsed},{'12345','67890'})
        for row in parsed:
            original = run.results.select_related('reference').get(reference__pmid=row['pmid']).reference
            self.assertEqual(bibliography_fields(row),bibliography_snapshot(original))
        return run

    def rescreen_and_bind(self):
        source = source_preview(self.project)
        self.assertEqual(source['counts']['included'],2)  # Human override wins over AI.
        with patch('core.rescreening.services.imports._dispatch'):
            batch = start_import(project=self.project,user=self.user,idempotency_key='screen1',preview=source)
        process_import(batch.pk)
        Task.objects.filter(pk=batch.task_id).update(status='completed')
        refs = list(RescreenReference.objects.active().select_related('source_reference'))
        self.assertEqual(len(refs),2)
        for ref in refs:
            self.assertEqual(bibliography_snapshot(ref),bibliography_snapshot(ref.source_reference))
            raw = ref.raw_metadata_versions.get()
            self.assertEqual(raw.raw_fields,ref.source_reference.raw_metadata_record.raw_fields)
            self.assertEqual(raw.source_extracted_fields,{'design':'RCT'})
            asset,_ = self.ready(name=f'{ref.pk}.pdf')
            bind_fulltext(reference=ref,asset=asset,user=self.user,expected_version=ref.input_version)
        return refs

    def evaluate_rescreen(self, refs):
        def provider(model, config):
            def generate(prompt):
                data = json.loads(prompt.split('\n')[-1])
                response = {'decision':'included','reason':'测试全文核对','criteria_results':[
                    {'criterion_id':c['id'],'judgment':'satisfied','reason':'满足标准','evidence_ids':[data['evidence'][0]['id']]}
                    for c in data['criteria']]}
                cfg = get_model_config(model)
                usage = normalize_provider_usage({'prompt_tokens':1000,'completion_tokens':100},provider=cfg['provider'],
                    model_id=model,provider_model=cfg['model'],region=cfg.get('region',''),service_tier=cfg.get('service_tier','standard'))
                return json.dumps(response,ensure_ascii=False),usage
            return Mock(generate_text=generate)
        with patch('core.ai.providers.provider_is_configured',return_value=True), \
             patch('core.rescreening.services.ai_execution.provider_is_configured',return_value=True), \
             patch('core.services.concurrency_service.refresh_task_slots',return_value=1), \
             patch('core.rescreening.services.ai_execution.get_provider',side_effect=provider), \
             patch('core.rescreening.services.ai_runs._dispatch'):
            run = start_run(project=self.project,user=self.user,ids=[r.pk for r in refs],criteria=['排除动物研究'],
                model_ids=[MODEL],expected_revision=refs[0].corpus.revision,idempotency_key='rescreen-full-chain')
            done = process_run(run.pk,expected_task_id=run.task_id)
        self.assertEqual(done.status,'completed')
        Task.objects.filter(pk=run.task_id).update(status='completed')
        for row in reference_query(self.project):
            self.assertEqual(row.suggestion_decision,'included')
            save_review(project=self.project,user=self.user,reference_id=row.pk,input_version=row.input_version,
                expected_version=0,criteria_revision_id=workspace_state(self.project,self.user)['configuration']['criteria_revision_id'],
                suggestion_id=row.suggestion_id,suggestion_revision=row.suggestion_revision,decision='included')

    def test_search_to_screening_rescreen_qa_and_real_exports_keeps_bibliography_and_raw_source(self):
        strategy = self.client.post('/api/research/strategies/',{'project_id':self.project.pk,'topic':'evidence',
            'groups':[{'name':'evidence','enabled':True,'terms':[{'text':'evidence','field':'tiab'}]}]},format='json')
        self.assertEqual(strategy.status_code,201,strategy.data)
        query = strategy.data['snapshot']['query']
        preview_run = self.search('pubmed',query,limit=50,preview=True,strategy_id=strategy.data['id'])
        denied = self.client.post(f'/api/research/searches/{preview_run.pk}/export/',{},format='json')
        self.assertEqual(denied.status_code,400)
        pubmed = self.search('pubmed',query,preview_id=preview_run.pk,strategy_id=strategy.data['id'])
        europe = self.search('europe_pmc','EXT_ID:12345')
        for run in (pubmed,europe): self.import_search(run)
        self.assertEqual(ScreeningReference.objects.count(),3)
        dedup = create_dedup_run(project=self.project,created_by=self.user); build_dedup_run(dedup.pk); complete_dedup_run(dedup.pk)
        dedup.refresh_from_db(); self.assertEqual(dedup.kept_count,2)
        group = dedup.groups.get(member_count=2)
        self.assertEqual(set(source_records_for_group(group).values_list('search_id',flat=True)),{pubmed.pk,europe.pk})
        self.initial_screening()
        refs = self.rescreen_and_bind(); self.evaluate_rescreen(refs)
        jobs = []
        for fmt in ('xlsx','xml','ris'):
            with patch('core.rescreening.services.exports._dispatch'):
                job = start_export(project=self.project,user=self.user,format=fmt,scope='all',mode='final',
                    idempotency_key=fmt,expected_fingerprint=fingerprint(self.project))
            jobs.append(job)
            process_export(job.pk,expected_task_id=job.task_id)
            Task.objects.filter(pk=job.task_id).update(status='completed')
            job.refresh_from_db(); self.assertEqual(job.status,'completed')
            self.assertTrue(Path(job.output.path).exists())
            for item in job.items.all():
                original = RescreenReference.objects.get(pk=item.reference_id_snapshot)
                self.assertEqual(item.payload['bibliography'],bibliography_snapshot(original))
                self.assertIn('source_response',item.payload['raw_metadata']['raw_fields'])
        info = preview(self.project)
        result = handoff(project=self.project,user=self.user,confirmation_token=info['confirmation_token'])
        self.assertEqual(result['imported'],2)
        self.assertEqual(handoff(project=self.project,user=self.user,confirmation_token=preview(self.project)['confirmation_token'])['imported'],0)
        for ref in QAReference.objects.all():
            source = ref.rescreen_source_snapshot
            self.assertEqual(source.bibliography,bibliography_snapshot(ref.source_rescreen_reference))
            raw = source.raw_metadata['raw_fields']
            record = pubmed.records.get(pk=raw['search']['record_id']) if raw['search']['source']=='pubmed' else europe.records.get(pk=raw['search']['record_id'])
            self.assertEqual(raw['source_response'],record.raw)
            self.assertEqual(raw['source_sha256'],record.raw_sha256)
            self.assertEqual(raw['search']['strategy_snapshot'],record.search.strategy_snapshot)
            ref.quality_method='QUADAS2';ref.save(update_fields=['quality_method'])
            def answers(model, prompt, package, evidence_snapshot):
                items=[]
                for signal in package['signal_items']:
                    judgment = '低' if signal['result_type']=='applicability' else '是'
                    if package['selected_chunks'] and package['selected_chunks'][0].get('evidence_spans'):
                        items.extend(validated_result({**package,'signal_items':[signal]},judgment=judgment))
                    else:
                        items.append({'signal_key':signal['signal_key'],'judgment':'不清楚','reason':'未找到相关全文证据',
                            'evidence_refs':[],'resolved_evidence':[],'validation_status':'no_evidence'})
                return items,{'prompt':10,'completion':2,'total':12},[],'a'*64
            with patch('core.quality.services.evidence_orchestrator_v2.call_model_v2',side_effect=answers):
                QAEvalHandler(self.project.pk,[ref.pk],'single',[MODEL],user_id=self.user.pk)._eval_one_ref(ref)
            ref.refresh_from_db(); self.assertEqual(ref.ai_eval_status,'completed')
            self.assertGreater(batch_confirm(ref,'adopt_ai',[],self.user),0)
            ref.refresh_from_db(); self.assertEqual(ref.review_status,'confirmed')
        _, content = export_qa_excel(self.project,'QUADAS2')
        book=load_workbook(io.BytesIO(content),read_only=True)
        parts={}
        for ref_id, part, value in list(book['复筛来源元数据'].values)[1:]: parts.setdefault(ref_id,[]).append((part,value))
        self.assertEqual(len(parts),2)
        for ref_id, values in parts.items():
            source=json.loads(''.join(value for _,value in sorted(values)))
            self.assertEqual(source['bibliography'],QASourceBibliographySnapshot.objects.get(qa_reference_id=ref_id).bibliography)
            self.assertIn('source_response',source['raw_metadata']['raw_fields'])
        book.close()
        xml=next(job for job in jobs if job.format=='xml')
        records=ET.parse(xml.output.path).getroot().findall('Reference')
        self.assertEqual(len(records),2)
        for node in records: self.assertEqual(json.loads(node.findtext('bibliography'))['title'],node.findtext('Title'))
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(f'/api/rescreening/exports/{xml.pk}/download/').status_code,404)
