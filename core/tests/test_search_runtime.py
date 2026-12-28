"""Metering, task fencing and shared resource limits for literature search."""
import copy
import io
import json
import time
import tempfile
from pathlib import Path
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from core.ai.usage_schema import normalize_provider_usage
from core.models import Project, Task
from core.models_billing import CreditReservation, TokenUsageLog, ModelUsageDetail
from core.research.errors import ResearchError
from core.research.models import LiteratureSearch, ResearchAICall, LiteratureRecord
from core.research.runtime import create_search, claim_search, recover_and_cleanup, cancel_search, persist_page
from core.research.ai import recover_ai_calls
from core.research.metadata import europe_pmc_record
from core.research.limits import budget
from core.services.credit_ledger_service import grant_batch_credits
from core.services.storage_quota_service import user_storage_usage_bytes
from core.tests.test_search_metadata import EUROPE_RECORD


def usage():
    return normalize_provider_usage({'prompt_tokens': 1000, 'completion_tokens': 100, 'total_tokens': 1100},
        provider='deepseek', model_id='deepseek-v4-flash', provider_model='deepseek-flash',
        region='global', service_tier='standard', provider_request_id='test-provider-request')


@override_settings(MODEL_WEIGHTED_BILLING_ENABLED=True, CREDIT_BATCH_LEDGER_ENABLED=True,
                   BILLING_RESERVATION_ENABLED=True, MODEL_WEIGHTED_BILLING_ALLOW_DRAFT=False)
class SearchAIBillingTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('search-ai-owner')
        self.project = Project.objects.create(name='Search AI', owner=self.user)
        from core.services.project_service import initialize_project
        initialize_project(self.project, self.user)
        grant_batch_credits(self.user, 10000, batch_type='manual', batch_key='search-ai-test')
        self.client = APIClient(); self.client.force_authenticate(self.user)
        self.endpoint = '/api/research/strategies/annotate/'
        self.payload = {'project_id': self.project.pk, 'terms': ['exercise']}
        patches = [patch('core.research.ai.provider_is_configured', return_value=True),
                   patch('core.research.ai.slots.try_acquire', return_value=True),
                   patch('core.research.ai.slots.release'),
                   patch('core.research.ai._invoke_provider', return_value=(' {"exercise":"运动"} ', usage()))]
        self.configured, self.slots, self.release, self.invoke = [p.start() for p in patches]
        for p in patches: self.addCleanup(p.stop)
        directory = tempfile.TemporaryDirectory(prefix='search-shared-executor-')
        self.addCleanup(directory.cleanup)
        runtime = override_settings(BASE_DIR=Path(directory.name), MEDIA_ROOT=Path(directory.name)/'media')
        runtime.enable(); self.addCleanup(runtime.disable)
        self.delivery = patch('core.executors.celery_tasks.execute_async_step.apply_async', return_value=SimpleNamespace(id='test-search-ai'))
        self.delivery.start(); self.addCleanup(self.delivery.stop)
        queue = patch('core.services.concurrency_service.get_queue_info', return_value={
            'position': 1, 'queue_length': 1, 'slots_free': 0, 'slots_total': 4})
        queue.start(); self.addCleanup(queue.stop)

    def test_short_annotation_has_small_output_cap(self):
        self.assertEqual(self.post().status_code, 200)
        self.assertEqual(self.invoke.call_args.args[1]['max_output_tokens'], 1408)

    def post(self, key='unique-ai-request', payload=None, endpoint=None):
        response = self.client.post(endpoint or self.endpoint, payload or self.payload, format='json', HTTP_IDEMPOTENCY_KEY=key)
        if response.status_code == 202:
            from core.executors.celery_tasks import execute_async_step
            row = ResearchAICall.objects.get(pk=response.data['call_id'])
            if row.task.status in ('pending', 'queuing'):
                try:
                    from celery.exceptions import Retry
                    with patch.object(execute_async_step, 'retry', side_effect=Retry()):
                        execute_async_step.run(row.task_id, 'search_ai', row.project_id)
                except Retry:
                    pass
                except (ResearchError, RuntimeError):
                    pass  # Worker persists failure; the client reads the result endpoint.
            return self.client.get(f'/api/research/ai-calls/{row.pk}/')
        return response

    def balance(self):
        self.user.credit_account.refresh_from_db()
        return self.user.credit_account.balance

    def test_known_usage_settles_once_and_duplicate_key_reuses_result(self):
        before = self.balance()
        first = self.post()
        self.assertEqual(first.status_code, 200, first.data)
        amount = first.data['billing']['credits_consumed']
        self.assertGreater(amount, 0)
        self.assertEqual(self.balance(), before-amount)
        second = self.post()
        self.assertEqual(second.data, first.data)
        self.assertEqual(self.invoke.call_count, 1)
        self.assertEqual(CreditReservation.objects.get().status, 'settled')
        self.assertEqual(TokenUsageLog.objects.count(), 1)
        self.assertEqual(ModelUsageDetail.objects.get().provider_request_id, 'test-provider-request')
        self.assertEqual(Task.objects.get(task_type='search_ai').status, 'completed')
        self.assertEqual(self.post(payload={**self.payload, 'definition': 'changed'}).status_code, 409)

    def test_suggestion_overflow_is_published_with_warning_and_settled_once(self):
        self.invoke.return_value=(json.dumps({'groups':[{'name':'成年人','definition':'成年人群',
            'free_terms':[f'adult term {i}' for i in range(31)],'mesh_candidates':[]}]}),usage())
        response=self.post(endpoint='/api/research/strategies/suggest/',payload={'project_id':self.project.pk,'topic':'成年人运动研究'})
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(len(response.data['groups'][0]['terms']),30)
        self.assertIn('31 个自由词',response.data['warnings'][0])
        row=ResearchAICall.objects.get()
        self.assertEqual(row.status,'completed')
        self.assertEqual(row.result['warnings'],response.data['warnings'])
        self.assertEqual(TokenUsageLog.objects.count(),1)

    def test_invalid_suggestion_reason_is_saved_and_returned_without_user_charge(self):
        before=self.balance()
        self.invoke.return_value=('{}',usage())
        response=self.post(endpoint='/api/research/strategies/suggest/',payload={'project_id':self.project.pk,'topic':'成年人运动研究'})
        self.assertEqual(response.status_code,502,response.data)
        row=ResearchAICall.objects.get()
        self.assertEqual(row.error_code,'search_protocol_invalid')
        self.assertIn('groups 必须是非空数组',row.error_message)
        self.assertIn(row.error_message,str(response.data))
        self.assertEqual(self.balance(),before)

    def test_output_length_stop_is_saved_and_explained_without_user_charge(self):
        before=self.balance()
        self.invoke.return_value=('{"groups":[', {**usage(),'finish_reason':'length'})
        response=self.post(endpoint='/api/research/strategies/suggest/',payload={'project_id':self.project.pk,'topic':'成年人运动研究'})
        self.assertEqual(response.status_code,502,response.data)
        row=ResearchAICall.objects.get()
        self.assertEqual(row.error_code,'search_output_truncated')
        self.assertIn('32768 tokens',row.error_message)
        self.assertEqual(row.response,'{"groups":[')
        self.assertEqual(self.balance(),before)
        config=self.invoke.call_args.args[1]
        self.assertEqual(config['max_output_tokens'],32768)
        self.assertEqual(config['response_format'],{'type':'json_object'})
        self.assertTrue(config['capture_finish_reason'])
        self.assertEqual(config['timeout'],170)

    def test_large_complete_response_is_not_rejected_by_old_64k_budget(self):
        raw=json.dumps({'groups':[{'name':f'概念{n}','definition':f'概念{n}的检索范围','free_terms':[f'term{i}' for i in range(30)],
            'mesh_candidates':[], 'annotation_zh':{f'term{i}':'术语中文注释'*16 for i in range(30)}} for n in range(8)]},ensure_ascii=False)
        self.assertGreater(len(raw.encode()),65536)
        self.invoke.return_value=(raw,{**usage(),'finish_reason':'stop'})
        response=self.post(endpoint='/api/research/strategies/suggest/',payload={'project_id':self.project.pk,'topic':'成年人运动研究'})
        self.assertEqual(response.status_code,200,response.data)
        self.assertEqual(len(response.data['groups']),8)
        self.assertTrue(all(len(g['terms'])==30 for g in response.data['groups']))
        self.assertEqual(ResearchAICall.objects.get().response,raw)

    def test_task_486_invalid_result_is_not_published_or_charged(self):
        raw=(Path(__file__).parent/'fixtures/research/task_486_concept_response.txt').read_text()
        self.invoke.return_value=(raw,{**usage(),'finish_reason':'stop'})
        before=self.balance()
        response=self.post(endpoint='/api/research/strategies/suggest/',payload={
            'project_id':self.project.pk,'topic':'可穿戴活动追踪器对成年人每日步数的影响'})
        self.assertEqual(response.status_code,502,response.data)
        row=ResearchAICall.objects.get()
        self.assertEqual(row.status,'failed')
        self.assertEqual(row.response,raw)
        self.assertEqual(row.result,{})
        self.assertEqual(self.balance(),before)
        self.assertEqual(self.invoke.call_args.args[1]['response_format'],{'type':'json_object'})
        self.assertEqual(TokenUsageLog.objects.count(),1)

    def test_ai_admission_uses_owners_quota_not_other_users_storage(self):
        from core.research.models import SearchResourceLock
        other = get_user_model().objects.create_user('other-search-storage')
        p = Project.objects.create(name='Other account storage',owner=other)
        LiteratureSearch.objects.create(project=p,source='pubmed',query='old',status='completed',storage_bytes=5*1024**3)
        SearchResourceLock.objects.update_or_create(key='storage',defaults={'used_bytes':5*1024**3})
        self.assertEqual(self.post().status_code,200)
        self.assertEqual(self.invoke.call_count,1)

    def test_ai_admission_explains_owner_quota_and_does_not_call_provider(self):
        self.user.profile.quota_storage_mb_override=0
        self.user.profile.save(update_fields=['quota_storage_mb_override'])
        response=self.post()
        self.assertEqual(response.status_code,413,response.data)
        self.assertIn('项目所属账户',str(response.data))
        self.invoke.assert_not_called()
        self.assertFalse(ResearchAICall.objects.exists())

    def test_researcher_is_charged_while_admin_is_not(self):
        self.user.profile.role = 'researcher'; self.user.profile.save(update_fields=['role'])
        before = self.balance()
        response = self.post()
        self.assertEqual(response.status_code, 200, response.data)
        self.assertLess(self.balance(), before)
        self.user.profile.role = 'admin'; self.user.profile.save(update_fields=['role'])
        before = self.balance()
        response = self.post(key='admin-request')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['billing']['credits_consumed'], 0)
        self.assertTrue(response.data['billing']['is_unlimited'])
        self.assertEqual(self.balance(), before)
        self.assertEqual(TokenUsageLog.objects.count(), 2)

    def test_insufficient_balance_and_full_slots_never_call_provider(self):
        from core.services.credit_ledger_service import consume_batch_credits
        consume_batch_credits(self.user, self.balance(), idempotency_key='empty-balance')
        response = self.post()
        self.assertEqual(response.status_code, 402, response.data)
        self.invoke.assert_not_called()
        grant_batch_credits(self.user, 10000, batch_type='manual', batch_key='search-ai-second-grant')
        before = self.balance()
        self.slots.return_value = False
        response = self.post(key='slots-full')
        self.assertEqual(response.status_code, 202, response.data)
        self.assertEqual(self.balance(), before)
        self.invoke.assert_not_called()
        self.assertEqual(Task.objects.order_by('-pk').first().status, 'queuing')

    def test_redis_failure_is_closed_and_refunds_hold(self):
        before = self.balance()
        self.slots.side_effect = RuntimeError('redis down')
        self.assertEqual(self.post().status_code, 409)
        self.assertEqual(self.balance(), before)
        self.invoke.assert_not_called()

    def test_bad_protocol_records_platform_cost_without_user_charge(self):
        before = self.balance()
        self.invoke.return_value = ('not JSON', usage())
        response = self.post()
        self.assertEqual(response.status_code, 502, response.data)
        self.assertEqual(self.balance(), before)
        detail = ModelUsageDetail.objects.get()
        self.assertEqual(detail.charge_bearer, 'platform')
        self.assertGreater(detail.estimated_cost_cny, 0)
        self.assertEqual(TokenUsageLog.objects.get().credits_consumed, 0)
        self.post()
        self.assertEqual(self.invoke.call_count, 1)

    def test_missing_usage_never_charges_and_no_automatic_provider_retry(self):
        before = self.balance()
        self.invoke.return_value = ('{"exercise":"运动"}', None)
        response = self.post()
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.data['code'], 'search_usage_missing')
        self.assertEqual(self.balance(), before)
        self.assertEqual(self.invoke.call_count, 1)
        self.assertEqual(CreditReservation.objects.get().status, 'released')

    def test_settlement_recovery_publishes_saved_result_without_calling_provider_again(self):
        with patch('core.research.ai.AIUsageSettlementService.settle', side_effect=RuntimeError('temporary ledger failure')):
            response = self.post()
        self.assertEqual(response.status_code, 202)
        row = ResearchAICall.objects.get()
        self.assertEqual(row.status, 'settling')
        self.assertTrue(row.result)
        self.assertEqual(CreditReservation.objects.get().status, 'reserved')
        ResearchAICall.objects.filter(pk=row.pk).update(created_at=timezone.now()-timedelta(minutes=5))
        Task.objects.filter(pk=row.task_id).update(started_at=timezone.now()-timedelta(minutes=5))
        self.assertEqual(recover_ai_calls(), 1)
        response = self.post()
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['annotations'], {'exercise': '运动'})
        self.assertEqual(self.invoke.call_count, 1)
        self.assertEqual(TokenUsageLog.objects.count(), 1)

    def test_inflight_cancellation_preserves_slot_until_response_and_is_platform_borne(self):
        from core.research.runtime import stop_platform_task
        before = self.balance()
        def stopped(*args):
            task = Task.objects.get(task_type='search_ai')
            self.assertTrue(stop_platform_task(task))
            self.release.assert_not_called()
            return '{"exercise":"运动"}', usage()
        self.invoke.side_effect = stopped
        response = self.post()
        self.assertEqual(response.status_code, 409, response.data)
        self.assertEqual(self.balance(), before)
        self.assertEqual(ModelUsageDetail.objects.get().charge_bearer, 'platform')
        self.release.assert_called_once()

    def test_cross_project_and_prompt_privilege_cannot_be_bypassed(self):
        other = get_user_model().objects.create_user('search-ai-other')
        self.client.force_authenticate(other)
        self.assertEqual(self.post().status_code, 403)
        self.client.force_authenticate(self.user)
        self.assertEqual(self.post(endpoint='/api/research/prompts/test/').status_code, 403)
        self.invoke.assert_not_called()

    def test_new_task_types_are_visible_but_generic_mutation_is_rejected(self):
        result = self.post(); self.assertEqual(result.status_code, 200, result.data)
        task = Task.objects.get(task_type='search_ai')
        self.assertEqual(self.client.get('/api/tasks/').status_code, 200)
        self.assertEqual(self.client.patch(f'/api/tasks/{task.pk}/', {'config': {}}, format='json').status_code, 400)
        self.assertEqual(self.client.delete(f'/api/tasks/{task.pk}/').status_code, 400)
        self.assertEqual(self.client.post(f'/api/tasks/{task.pk}/resume/').status_code, 400)

    def test_stale_request_is_recovered_and_storage_is_not_held_forever(self):
        result = self.post(); self.assertEqual(result.status_code, 200)
        row = ResearchAICall.objects.get()
        ResearchAICall.objects.filter(pk=row.pk).update(finished_at=timezone.now()-timedelta(days=31))
        recover_ai_calls()
        response = self.post()
        self.assertEqual(response.status_code, 410)
        self.assertEqual(self.invoke.call_count, 1)
        self.assertEqual(TokenUsageLog.objects.count(), 1)


    def test_process_interruption_releases_unknown_usage_hold_on_recovery(self):
        before = self.balance()
        self.invoke.side_effect = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.post()
        row = ResearchAICall.objects.get()
        self.assertEqual(CreditReservation.objects.get().status, 'reserved')
        ResearchAICall.objects.filter(pk=row.pk).update(created_at=timezone.now()-timedelta(minutes=5))
        Task.objects.filter(pk=row.task_id).update(started_at=timezone.now()-timedelta(minutes=5))
        self.assertEqual(recover_ai_calls(), 1)
        self.assertEqual(self.balance(), before)
        self.assertEqual(CreditReservation.objects.get().status, 'released')
        row.refresh_from_db(); self.assertEqual(row.status, 'failed')
        self.assertFalse(TokenUsageLog.objects.exists())
        self.release.assert_called()


    def test_replay_keeps_original_model_after_default_model_changes(self):
        first = self.post()
        self.assertEqual(first.status_code, 200)
        with override_settings(LITERATURE_SEARCH_AI_MODEL_ID='qwen3-7-max'):
            second = self.post()
        self.assertEqual(second.data, first.data)
        self.assertEqual(self.invoke.call_count, 1)

    def test_active_hold_blocks_project_deletion_until_recovered(self):
        self.invoke.side_effect = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt): self.post()
        row = ResearchAICall.objects.get()
        with patch('core.services.project_service.cleanup_project_files') as cleanup:
            response = self.client.delete(f'/api/projects/{self.project.pk}/')
            self.assertEqual(response.status_code, 403, response.data)
            cleanup.assert_not_called()
            ResearchAICall.objects.filter(pk=row.pk).update(created_at=timezone.now()-timedelta(minutes=5))
            Task.objects.filter(pk=row.task_id).update(started_at=timezone.now()-timedelta(minutes=5))
            recover_ai_calls()
            self.assertEqual(self.client.delete(f'/api/projects/{self.project.pk}/').status_code, 204)
            cleanup.assert_called_once()
        self.assertEqual(CreditReservation.objects.get().status, 'released')


    def test_boot_reconciliation_recovers_saved_result_before_marking_task_failed(self):
        from core.operations.services import reconcile_interrupted_tasks
        with patch('core.research.ai.AIUsageSettlementService.settle', side_effect=RuntimeError('ledger unavailable')):
            self.assertEqual(self.post().status_code, 202)
        with patch('core.services.concurrency_service.reset_slots'):
            report = reconcile_interrupted_tasks(apply=True)
        self.assertEqual(report['repaired'][0]['action'], 'recover_search_journal')
        self.assertEqual(self.post().status_code, 200)
        self.assertEqual(self.invoke.call_count, 1)
        self.assertEqual(CreditReservation.objects.get().status, 'settled')


class SearchRuntimeTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('search-runtime-owner')
        self.project = Project.objects.create(name='Search runtime', owner=self.user)

    def create(self, project=None):
        return create_search(project=project or self.project, user=self.user, source='europe_pmc', query='evidence',
                             limit=0, provenance={}, strategy_snapshot={})

    def test_claim_is_exclusive_and_global_capacity_requeues(self):
        run = self.create()
        claimed, acquired = claim_search(run.pk)
        self.assertTrue(acquired)
        self.assertTrue(claimed.execution_token)
        self.assertFalse(claim_search(run.pk)[1])
        with override_settings(LITERATURE_SEARCH_GLOBAL_RUNNING=1):
            another = Project.objects.create(name='Another', owner=self.user)
            waiting = self.create(another)
            self.assertIsNone(claim_search(waiting.pk)[1])
            waiting.task.refresh_from_db(); self.assertEqual(waiting.task.status, 'queuing')
        cancel_search(claimed)
        self.assertTrue(claim_search(waiting.pk)[1])

    def test_user_and_global_pending_limits(self):
        self.create()
        another = Project.objects.create(name='Another', owner=self.user)
        with override_settings(LITERATURE_SEARCH_USER_PENDING=1):
            with self.assertRaises(ResearchError) as caught: self.create(another)
        self.assertEqual(caught.exception.status, 429)
        self.assertEqual(Task.objects.count(), 1)

    def test_late_page_cannot_write_after_cancel_or_recovery(self):
        run, _ = claim_search(self.create().pk)
        cancel_search(run)
        with self.assertRaises(ResearchError): persist_page(run, [europe_pmc_record(EUROPE_RECORD)])
        self.assertFalse(LiteratureRecord.objects.exists())

    def test_plan_storage_quota_rejects_page_without_losing_saved_records(self):
        run, _ = claim_search(self.create().pk)
        run.total = 2
        data = europe_pmc_record(EUROPE_RECORD)
        persist_page(run, [data])
        self.user.profile.quota_storage_mb_override = 0; self.user.profile.save(update_fields=['quota_storage_mb_override'])
        second = copy.deepcopy(data); second['identifier'] = 'second'
        with self.assertRaises(ResearchError) as caught: persist_page(run, [second])
        self.assertEqual(caught.exception.code, 'storage_quota_exceeded')
        self.assertIn('项目所属账户', str(caught.exception))
        self.assertIn('已获取的题录已保留', str(caught.exception))
        self.assertEqual(LiteratureRecord.objects.count(), 1)
        run.refresh_from_db(); self.assertEqual(run.retrieved, 1)

    @override_settings(LITERATURE_SEARCH_GLOBAL_STORAGE_MB=1, LITERATURE_SEARCH_RUN_STORAGE_MB=1)
    def test_other_users_and_legacy_snapshot_budgets_do_not_block_account_quota(self):
        from core.research.models import SearchResourceLock
        other = get_user_model().objects.create_user('large-search-owner')
        project = Project.objects.create(name='Large unrelated search', owner=other)
        LiteratureSearch.objects.create(project=project, source='pubmed', query='old search',
            status='completed', storage_bytes=5*1024**3)
        SearchResourceLock.objects.update_or_create(key='storage', defaults={'used_bytes':5*1024**3})
        self.user.profile.quota_storage_mb_override = 512
        self.user.profile.save(update_fields=['quota_storage_mb_override'])
        run, _ = claim_search(self.create().pk)
        # Queued jobs created before this change retain both obsolete limits.
        run.limits_snapshot.update(run_storage_bytes=128*1024**2, global_storage_bytes=4*1024**3)
        run.storage_bytes = 129*1024**2
        run.save(update_fields=['limits_snapshot', 'storage_bytes'])
        run.total = 1
        persist_page(run, [europe_pmc_record(EUROPE_RECORD)])
        run.refresh_from_db()
        self.assertEqual(run.retrieved, 1)
        self.assertGreater(run.storage_bytes, 128*1024**2)
        self.assertNotIn('global_storage_bytes', budget())
        self.assertNotIn('run_storage_bytes', budget())
        from core.research.models import SearchStrategy
        from core.research.runtime import save_configuration
        config = save_configuration(SearchStrategy, project=self.project, user=self.user,
                                    field='snapshot', value={'query':'within owner quota'})
        self.assertTrue(config.pk)

    def test_storage_quota_uses_project_owner_and_shared_projects_cannot_bypass_it(self):
        owner = get_user_model().objects.create_user('project-storage-owner')
        owner.profile.quota_storage_mb_override = 0
        owner.profile.save(update_fields=['quota_storage_mb_override'])
        other_project = Project.objects.create(name='Shared project', owner=owner)
        with self.assertRaises(ResearchError) as caught:
            self.create(other_project)
        self.assertEqual(caught.exception.code, 'storage_quota_exceeded')
        self.assertFalse(LiteratureSearch.objects.exists())
        self.assertFalse(Task.objects.exists())

    def test_progress_storage_recovery_and_expiration_preserve_linked_imports(self):
        run, _ = claim_search(self.create().pk)
        run.total = 1
        persist_page(run, [europe_pmc_record(EUROPE_RECORD)])
        self.assertGreater(user_storage_usage_bytes(self.user), 0)
        before = run.storage_bytes
        LiteratureSearch.objects.filter(pk=run.pk).update(heartbeat_at=timezone.now()-timedelta(minutes=5))
        result = recover_and_cleanup()
        self.assertEqual(result['recovered'], 1)
        run.refresh_from_db(); self.assertEqual(run.status, 'partial')
        self.assertEqual(run.records.count(), 1)
        LiteratureSearch.objects.filter(pk=run.pk).update(finished_at=timezone.now()-timedelta(days=31))
        result = recover_and_cleanup()
        self.assertEqual(result['purged_records'], 0)
        run.refresh_from_db()
        self.assertEqual(run.status, 'partial')
        self.assertEqual(run.records.count(), 1)
        self.assertEqual(run.storage_bytes, before)
        self.assertGreater(run.storage_bytes, 0)
        self.assertEqual(user_storage_usage_bytes(self.user), run.storage_bytes)

    @override_settings(LITERATURE_SEARCH_RETENTION_DAYS=30)
    def test_only_previews_expire(self):
        from core.research.api import search_payload
        old = timezone.now() - timedelta(days=31)
        full, preview = [LiteratureSearch.objects.create(project=self.project, source='pubmed',
            query='asthma', status='completed', finished_at=old, provenance={'purpose': purpose})
            for purpose in ('full', 'preview')]
        self.assertIsNone(search_payload(full)['retention_expires_at'])
        self.assertIsNotNone(search_payload(preview)['retention_expires_at'])
        recover_and_cleanup()
        full.refresh_from_db()
        preview.refresh_from_db()
        self.assertEqual((full.status, preview.status), ('completed', 'expired'))

    def test_old_network_budget_does_not_interrupt_paging_or_shrink_response_limit(self):
        from core.research.search import run_search
        run = self.create()
        run.limits_snapshot['network_bytes'] = 2
        run.save(update_fields=['limits_snapshot'])
        run, _ = claim_search(run.pk)
        def page(session, url, params):
            self.assertEqual(session._search_max_bytes, 8 * 1024 * 1024)
            identifier = '12345' if params['cursorMark'] == '*' else '12346'
            return Mock(content=b'{}', json=lambda: {'hitCount': 2, 'nextCursorMark': 'more',
                'resultList': {'result': [dict(EUROPE_RECORD, id=identifier)]}})
        with patch('core.research.search.request', side_effect=page):
            run_search(run)
        run.refresh_from_db()
        self.assertEqual((run.status, run.retrieved, run.provenance['network_bytes']), ('completed', 2, 4))

    def test_zero_limit_stops_at_disclosed_record_budget_as_partial(self):
        from core.research.search import run_search
        with override_settings(LITERATURE_SEARCH_MAX_RECORDS=1):
            run, _ = claim_search(self.create().pk)
        with patch('core.research.search.request', return_value=Mock(content=b'{}', json=lambda: {
            'hitCount': 20, 'resultList': {'result': [EUROPE_RECORD]}, 'nextCursorMark': 'more'})) as request:
            run_search(run)
        run.refresh_from_db()
        self.assertEqual((run.status, run.retrieved), ('partial', 1))
        self.assertEqual(request.call_count, 1)
        self.assertIn('上限', run.error)


class SearchNetworkTests(SimpleTestCase):
    @patch('core.research.network._get_redis')
    def test_rate_limiter_failure_never_bypasses_global_pacing(self, redis):
        from core.research.network import paced
        redis.side_effect = RuntimeError('offline')
        with self.assertRaises(ResearchError) as caught: paced('https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi')
        self.assertEqual(caught.exception.code, 'search_limiter_unavailable')

    @patch('core.research.network.paced')
    @patch('core.research.network._open_pinned')
    def test_stream_byte_limits_and_slow_response_deadline(self, opening, paced):
        from core.research.network import bounded_get
        response = Mock(status=200)
        response.getheader.side_effect = lambda key, default=None: {'Content-Length': '999999999'}.get(key, default)
        connection = Mock(); opening.return_value = (connection, response)
        with self.assertRaises(ResearchError) as caught: bounded_get('https://www.ebi.ac.uk/test', {}, max_bytes=100)
        self.assertEqual(caught.exception.code, 'search_response_too_large')
        response.read1.assert_not_called(); response.close.assert_called(); connection.close.assert_called()
        response.reset_mock(); response.getheader.side_effect = lambda key, default=None: default
        response.read1.return_value = b'x'
        with patch('core.research.network.time.monotonic', side_effect=[0, 1, 2, 3, 40]):
            with self.assertRaises(ResearchError) as caught: bounded_get('https://www.ebi.ac.uk/test', {})
        self.assertEqual(caught.exception.code, 'search_network_timeout')
        response.read1.assert_called_once()

    def test_provider_process_has_a_real_wall_clock_timeout(self):
        from core.research.ai import _invoke_provider
        started = time.monotonic()
        with patch('core.research.ai.budget', return_value={'ai_seconds': .05}):
            with self.assertRaises(ResearchError) as caught:
                _invoke_provider('deepseek-v4-flash', {'api_key': 'test', 'api_url': 'http://127.0.0.1:9'}, 'test')
        self.assertEqual(caught.exception.code, 'search_provider_unknown')
        self.assertLess(time.monotonic()-started, 3)


class SearchTransportIntegrationTests(SimpleTestCase):
    def test_slow_headers_obey_wall_deadline(self):
        import socket
        import threading
        from core.research.network import deadline_response
        client, server = socket.socketpair()
        self.addCleanup(client.close); self.addCleanup(server.close)
        def feed():
            try:
                for part in b'HTTP/1.1 200 OK\r\nX-Slow: 12345678901234567890\r\n\r\n':
                    server.sendall(bytes([part]))
                    time.sleep(.02)
            except OSError:
                pass
        thread = threading.Thread(target=feed, daemon=True); thread.start()
        started = time.monotonic()
        response = deadline_response(started+.15, lambda: None)(client)
        self.addCleanup(response.close)
        with self.assertRaises((ResearchError, TimeoutError)):
            response.begin()
        self.assertLess(time.monotonic()-started, .8)

    def test_real_child_runs_standard_provider_with_mock_http(self):
        import subprocess
        import sys
        from core.research.ai import _invoke_provider
        original_run = subprocess.run
        # No listening port or real vendor traffic is needed in restricted CI.
        script = """
import requests
from types import SimpleNamespace
body = {'id': 'local-test-only', 'model': 'deepseek-flash',
        'choices': [{'message': {'content': '{"exercise":"运动"}'}, 'finish_reason': 'stop'}],
        'usage': {'prompt_tokens': 10, 'completion_tokens': 5, 'total_tokens': 15}}
def fake_post(url, headers, json, timeout):
    assert url == 'http://local-test.invalid/v1/chat/completions'
    assert json['max_tokens'] == 32768
    assert json['response_format'] == {'type': 'json_object'}
    assert headers['Authorization'] == 'Bearer local-test-key'
    return SimpleNamespace(status_code=200, headers={}, json=lambda: body)
requests.post = fake_post
from core.research.provider_runner import main
main()
"""
        def isolated_run(args, **kwargs):
            return original_run([sys.executable, '-c', script], **kwargs)
        with patch('core.research.ai.subprocess.run', side_effect=isolated_run):
            response, stats = _invoke_provider('deepseek-v4-flash', {
                'id': 'deepseek-v4-flash', 'provider': 'deepseek', 'model': 'deepseek-flash', 'api_key': 'local-test-key',
                'api_url': 'http://local-test.invalid/v1', 'max_output_tokens': 32768, 'capture_finish_reason': True,
                'response_format': {'type':'json_object'},
                'timeout': 2, 'region': 'global', 'service_tier': 'standard'}, 'exercise')
        self.assertEqual(json.loads(response), {'exercise': '运动'})
        self.assertEqual(stats['total'], 15)
        self.assertEqual(stats['finish_reason'],'stop')
        self.assertEqual(stats['call_details'][0]['provider_request_id'], 'local-test-only')


class SearchQuotaAndRecoveryTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('search-quota-owner')
        self.project = Project.objects.create(name='Quota project', owner=self.user)

    def create(self, **changes):
        return create_search(project=self.project, user=self.user, source='europe_pmc', query='evidence',
                             limit=0, provenance=changes, strategy_snapshot={})

    @override_settings(SCREENING_IMPORT_MAX_REFERENCES=1, LITERATURE_SEARCH_MAX_RECORDS=100000)
    def test_full_search_independent_of_full_screening_corpus(self):
        from core.screening.models import ScreeningCorpus
        ScreeningCorpus.objects.create(project=self.project, active_reference_count=1)
        run = self.create()
        self.assertEqual(run.limits_snapshot['max_records'], 100000)
        self.assertNotIn('network_bytes', run.limits_snapshot)

    def test_configuration_versions_are_included_in_storage_quota(self):
        from core.research.models import SearchStrategy
        from core.research.runtime import save_configuration, global_storage
        row = save_configuration(SearchStrategy, project=self.project, user=self.user,
                                 field='snapshot', value={'query': 'evidence'})
        self.assertEqual(user_storage_usage_bytes(self.user), row.storage_bytes)
        self.assertEqual(global_storage(), row.storage_bytes)
        self.user.profile.quota_storage_mb_override = 0; self.user.profile.save(update_fields=['quota_storage_mb_override'])
        with self.assertRaises(ResearchError) as caught:
            save_configuration(SearchStrategy, project=self.project, user=self.user, field='snapshot', value={'query': 'new'})
        self.assertEqual(caught.exception.code, 'storage_quota_exceeded')
        self.assertEqual(SearchStrategy.objects.count(), 1)

    def test_global_budget_counts_empty_searches_and_reconciles_deleted_projects(self):
        import tempfile
        from pathlib import Path
        from core.research.runtime import global_storage, reconcile_storage
        run = self.create()
        self.assertGreater(global_storage(), 0)
        self.assertEqual(global_storage(), run.storage_bytes)
        # Project cleanup must never touch the real workspace when testing deletion.
        with tempfile.TemporaryDirectory() as directory, override_settings(BASE_DIR=Path(directory), MEDIA_ROOT=Path(directory)/'media'):
            self.project.delete()
        self.assertEqual(reconcile_storage(), 0)

    def test_linked_results_are_not_expired_or_purged(self):
        from core.screening.models import ScreeningCorpus, ReferenceImportBatch
        from core.research.runtime import finish_task
        run, _ = claim_search(self.create().pk); run.total = 1
        persist_page(run, [europe_pmc_record(EUROPE_RECORD)])
        corpus = ScreeningCorpus.objects.create(project=self.project)
        batch = ReferenceImportBatch.objects.create(project=self.project, corpus=corpus, operation='add',
            base_revision=0, target_revision=1)
        LiteratureSearch.objects.filter(pk=run.pk).update(status='completed', screening_batch=batch,
            finished_at=timezone.now()-timedelta(days=31))
        finish_task(run.task, 'completed')
        self.assertEqual(recover_and_cleanup()['purged_records'], 0)
        self.assertEqual(run.records.count(), 1)

    def test_task_stop_endpoint_and_queued_timeout_are_synchronized(self):
        run = self.create()
        client = APIClient(); client.force_authenticate(self.user)
        response = client.post(f'/api/tasks/{run.task_id}/stop/', {}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        run.refresh_from_db(); run.task.refresh_from_db()
        self.assertEqual((run.status, run.task.status), ('cancelled', 'stopped'))
        run = self.create()
        LiteratureSearch.objects.filter(pk=run.pk).update(created_at=timezone.now()-timedelta(minutes=20))
        self.assertFalse(claim_search(run.pk)[1])
        run.refresh_from_db(); run.task.refresh_from_db()
        self.assertEqual((run.status, run.task.status), ('failed', 'failed'))

    def test_boot_reconciliation_closes_interrupted_search_immediately(self):
        from core.operations.services import reconcile_interrupted_tasks
        run, _ = claim_search(self.create().pk)
        with patch('core.services.concurrency_service.reset_slots'):
            preview = reconcile_interrupted_tasks()
            self.assertEqual(preview['found'][0]['action'], 'recover_search_journal')
            report = reconcile_interrupted_tasks(apply=True)
        self.assertEqual(report['repaired'][0]['task_id'], run.task_id)
        run.refresh_from_db(); run.task.refresh_from_db()
        self.assertEqual((run.status, run.task.status), ('failed', 'failed'))
