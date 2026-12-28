"""Exercise the public launcher/executor/log APIs, rather than only domain functions."""
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from celery.exceptions import Retry
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone

from core.executors.celery_tasks import execute_async_step, check_task_timeout
from core.models import ActivityLog, Project, Task
from core.research.models import LiteratureSearch, ResearchAICall, ResearchPromptVersion
from core.research.runtime import create_search, claim_search, cancel_search
from core.services.progress_service import read_task_logs
from core.step_config import get_timeout
from core.tests import test_search_runtime as fixtures
from core.workflow.services import task_launcher


@override_settings(MODEL_WEIGHTED_BILLING_ENABLED=True, CREDIT_BATCH_LEDGER_ENABLED=True,
                   BILLING_RESERVATION_ENABLED=True, MODEL_WEIGHTED_BILLING_ALLOW_DRAFT=False)
class SearchPlatformTaskTests(TestCase):
    setUp = fixtures.SearchAIBillingTests.setUp

    def submit_ai(self, key='platform-ai', payload=None, endpoint=None):
        return self.client.post(endpoint or self.endpoint, payload or self.payload,
            format='json', HTTP_IDEMPOTENCY_KEY=key)

    def run_ai(self, response):
        return execute_async_step.run(response.data['task_id'], 'search_ai', self.project.pk)

    def test_ai_submissions_use_neither_helper_rate_nor_fixed_pending_cap(self):
        for index in range(31):
            response = self.submit_ai(key=f'queued-{index}')
            self.assertEqual(response.status_code, 202, response.data)
        self.assertEqual(ResearchAICall.objects.filter(status='pending').count(), 31)
        self.invoke.assert_not_called()
        with patch('core.research.runtime.throttle') as throttle:
            for action in ('suggest', 'suggest-group', 'annotate', 'translate-terms'):
                response = self.submit_ai(key=action, payload={**self.payload, 'concept': 'exercise', 'topic': 'exercise'},
                    endpoint=f'/api/research/strategies/{action}/')
                self.assertEqual(response.status_code, 202, response.data)
            throttle.assert_not_called()
            self.client.post('/api/research/strategies/compile/', self.payload, format='json')
            throttle.assert_called_once_with(self.user)

    def test_http_ai_only_enqueues_and_replay_never_dispatches_twice(self):
        with patch.object(task_launcher, 'create_step_task', wraps=task_launcher.create_step_task) as create, \
             patch.object(task_launcher, 'dispatch_step_task', wraps=task_launcher.dispatch_step_task) as dispatch:
            first = self.submit_ai()
            second = self.submit_ai()
        self.assertEqual((first.status_code, second.status_code), (202, 202))
        self.assertEqual(first.data, second.data)
        self.invoke.assert_not_called()
        create.assert_called_once()
        dispatch.assert_called_once()
        task = Task.objects.get()
        self.assertEqual(task.status, 'pending')
        self.assertEqual(ActivityLog.objects.filter(operation_type='task_start_search_ai').count(), 1)
        self.assertNotIn('operation_snapshot', task.config)
        self.assertNotIn('prompt', task.config)
        self.assertTrue(self.run_ai(first))
        self.assertFalse(self.run_ai(first))
        self.assertEqual(self.invoke.call_count, 1)
        final = self.client.get(f"/api/research/ai-calls/{first.data['call_id']}/")
        self.assertEqual(final.status_code, 200)
        self.assertEqual(final.data['annotations'], {'exercise': '运动'})
        task.refresh_from_db()
        self.assertEqual(task.stage.stage_key, 'SEARCH')
        self.assertEqual(task.step.step_key, 'search_ai')
        from core.storage_layout import existing_project_file
        self.assertFalse(Path(task.log_file).is_absolute())
        self.assertTrue(existing_project_file(task.log_file, task.project_id).is_file())
        logs = self.client.get(f'/api/tasks/{task.pk}/logs/')
        self.assertEqual(logs.status_code, 200)
        self.assertIn('[AI辅助完成]', logs.data['log_content'])
        self.assertIn('[完成]', task.logs)
        self.assertEqual(self.submit_ai().data, final.data)

    def test_retrieval_uses_public_creation_dispatch_and_reports_page_progress(self):
        with patch.object(task_launcher, 'create_step_task', wraps=task_launcher.create_step_task) as create:
            response = self.client.post('/api/research/searches/', {'project_id': self.project.pk,
                'source': 'europe_pmc', 'query': 'evidence', 'preview': True}, format='json')
        self.assertEqual(response.status_code, 202, response.data)
        create.assert_called_once()
        with patch('core.research.search.request', return_value=Mock(content=b'{}', json=lambda: {
                'hitCount': 1, 'resultList': {'result': [fixtures.EUROPE_RECORD]}})):
            self.assertTrue(execute_async_step.run(response.data['task_id'], 'literature_search', self.project.pk))
        task = Task.objects.get(pk=response.data['task_id'])
        self.assertEqual((task.status, task.progress), ('completed', 1))
        self.assertEqual(task.stage.stage_key, 'SEARCH')
        logs = read_task_logs(task.pk)['log_content']
        self.assertIn('[进度] 1/1', logs)
        self.assertIn('[检索完成]', logs)
        self.assertEqual(ActivityLog.objects.filter(operation_type='task_start_literature_search').count(), 1)
        self.invoke.assert_not_called()

    def test_retrieval_capacity_wait_reuses_common_queue_and_can_continue(self):
        first = create_search(project=self.project, user=self.user, source='pubmed', query='first',
            limit=50, provenance={}, strategy_snapshot={})
        claim_search(first.pk)
        other = Project.objects.create(owner=self.user, name='Queued project')
        from core.services.project_service import initialize_project
        initialize_project(other, self.user)
        waiting = create_search(project=other, user=self.user, source='europe_pmc', query='second',
            limit=50, provenance={}, strategy_snapshot={})
        with override_settings(LITERATURE_SEARCH_GLOBAL_RUNNING=1), \
             patch.object(execute_async_step, 'retry', side_effect=Retry()) as retry:
            with self.assertRaises(Retry):
                execute_async_step.run(waiting.task_id, 'literature_search', other.pk)
        retry.assert_called_once_with(countdown=5, max_retries=181)
        waiting.task.refresh_from_db(); waiting.refresh_from_db()
        self.assertEqual((waiting.status, waiting.task.status), ('pending', 'queuing'))
        self.assertIn('[排队]', read_task_logs(waiting.task_id)['log_content'])
        cancel_search(first)
        with patch('core.research.search.request', return_value=Mock(content=b'{}', json=lambda: {
                'hitCount': 0, 'resultList': {'result': []}})):
            self.assertTrue(execute_async_step.run(waiting.task_id, 'literature_search', other.pk))
        self.assertIn('[排队]', read_task_logs(waiting.task_id)['log_content'])
        self.assertIn('[检索完成]', read_task_logs(waiting.task_id)['log_content'])

    def test_queued_ai_stop_uses_common_activity_and_never_calls_model(self):
        response = self.submit_ai()
        task = Task.objects.get(pk=response.data['task_id'])
        self.assertEqual(self.client.post(f'/api/tasks/{task.pk}/stop/', {}, format='json').status_code, 200)
        self.assertFalse(self.run_ai(response))
        self.assertEqual(ActivityLog.objects.filter(operation_type='task_stop').count(), 1)
        self.assertEqual(self.client.get(f"/api/research/ai-calls/{response.data['call_id']}/").status_code, 409)
        self.assertNotIn('初始化', read_task_logs(task.pk)['log_content'])
        self.invoke.assert_not_called()

    def test_ai_uses_common_slot_queue_without_a_second_domain_acquisition(self):
        from core.models_billing import CreditReservation
        response = self.submit_ai()
        self.slots.return_value = False
        with patch.object(execute_async_step, 'retry', side_effect=Retry()):
            with self.assertRaises(Retry):
                self.run_ai(response)
        task = Task.objects.get(pk=response.data['task_id'])
        self.assertEqual(task.status, 'queuing')
        self.assertEqual(task.config['queue_info']['position'], 1)
        self.assertFalse(CreditReservation.objects.exists())
        self.invoke.assert_not_called()
        self.slots.return_value = True
        self.assertTrue(self.run_ai(response))
        self.assertEqual(self.slots.call_count, 2)  # One queue attempt and one public claim.
        self.assertEqual(self.invoke.call_count, 1)

    def test_ai_recovery_distinguishes_queue_time_from_execution_time(self):
        from core.research.ai import recover_ai_calls
        response = self.submit_ai()
        row = ResearchAICall.objects.get(pk=response.data['call_id'])
        ResearchAICall.objects.filter(pk=row.pk).update(created_at=timezone.now()-timedelta(minutes=2))
        self.assertEqual(recover_ai_calls(), 0)
        ResearchAICall.objects.filter(pk=row.pk).update(status='running', created_at=timezone.now()-timedelta(hours=1))
        Task.objects.filter(pk=row.task_id).update(status='running', started_at=timezone.now())
        self.assertEqual(recover_ai_calls(), 0)
        from core.research.limits import budget
        Task.objects.filter(pk=row.task_id).update(started_at=timezone.now()-timedelta(seconds=budget()['ai_seconds']+61))
        self.assertEqual(recover_ai_calls(), 1)
        row.refresh_from_db()
        self.assertEqual(row.status, 'failed')

    def test_recovery_rechecks_a_queue_to_running_race_under_the_row_lock(self):
        from core.research import ai
        response = self.submit_ai()
        row = ResearchAICall.objects.get(pk=response.data['call_id'])
        ResearchAICall.objects.filter(pk=row.pk).update(created_at=timezone.now()-timedelta(hours=1))
        original = ai.resource_lock
        def worker_started(key):
            ResearchAICall.objects.filter(pk=row.pk).update(status='running')
            Task.objects.filter(pk=row.task_id).update(status='running', started_at=timezone.now())
            return original(key)
        with patch('core.research.ai.resource_lock', side_effect=worker_started):
            self.assertEqual(ai.recover_ai_calls(), 0)
        row.refresh_from_db()
        self.assertEqual(row.status, 'running')
        self.invoke.assert_not_called()

    def test_retrieval_page_cancel_has_the_same_stop_audit(self):
        run = create_search(project=self.project, user=self.user, source='pubmed', query='evidence',
            limit=50, provenance={}, strategy_snapshot={})
        response = self.client.post(f'/api/research/searches/{run.pk}/cancel/', {}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(ActivityLog.objects.filter(operation_type='task_stop',
            operation_detail__task_id=run.task_id).exists())

    def test_dispatch_failure_is_terminal_in_both_platform_and_business_journals(self):
        with patch('core.executors.celery_tasks.execute_async_step.apply_async', side_effect=RuntimeError('offline')):
            response = self.submit_ai()
        self.assertEqual(response.status_code, 503)
        row = ResearchAICall.objects.get()
        self.assertEqual((row.status, row.task.status), ('failed', 'failed'))
        self.assertEqual(self.submit_ai().status_code, 503)
        self.invoke.assert_not_called()

    def test_timeout_fences_provider_and_recovers_journal_even_if_revoke_fails(self):
        response = self.submit_ai()
        row = ResearchAICall.objects.get()
        row.status = 'running'; row.save(update_fields=['status'])
        Task.objects.filter(pk=row.task_id).update(status='running',
            started_at=timezone.now()-timedelta(seconds=get_timeout('search_ai')+1))
        with patch('platform_backend.celery.app.control.revoke', side_effect=NotImplementedError('threads')):
            check_task_timeout.run()
        row.refresh_from_db(); row.task.refresh_from_db()
        self.assertEqual((row.status, row.task.status), ('failed', 'failed'))
        self.assertEqual(self.client.get(f'/api/research/ai-calls/{row.pk}/').status_code, 409)
        self.invoke.assert_not_called()
        self.assertFalse(self.run_ai(response))

    def test_prompt_configuration_is_frozen_before_worker_runs(self):
        from core.research.prompts import DEFAULTS
        original = {**DEFAULTS, 'topic_prompt': '原始提示词配置，需要完整冻结。'}
        revision = ResearchPromptVersion.objects.create(project=self.project, config=original)
        response = self.submit_ai(endpoint='/api/research/strategies/suggest/',
            payload={'project_id': self.project.pk, 'topic': 'exercise and cognition'})
        self.assertEqual(response.status_code, 202)
        ResearchPromptVersion.objects.create(project=self.project, config=DEFAULTS)
        with patch('core.research.strategy.suggest', return_value={'groups': []}) as suggest:
            self.run_ai(response)
        suggest.assert_called_once_with('exercise and cognition', config=original)
        row = ResearchAICall.objects.get()
        self.assertEqual(row.result['prompt_revision'], revision.pk)
        self.assertEqual(row.operation_snapshot['prompt_config'], original)

    def test_result_polling_is_project_scoped(self):
        response = self.submit_ai()
        other = get_user_model().objects.create_user('search-result-outsider')
        self.client.force_authenticate(other)
        self.assertEqual(self.client.get(f"/api/research/ai-calls/{response.data['call_id']}/").status_code, 404)

    def test_worker_hard_limits_and_serializer_use_central_configuration(self):
        response = self.submit_ai()
        with patch('core.executors.celery_tasks.execute_async_step.apply_async', return_value=SimpleNamespace(id='shared-worker')) as send:
            task_launcher.dispatch_step_task(Task.objects.get(pk=response.data['task_id']))
        self.assertEqual(send.call_args.kwargs['time_limit'], get_timeout('search_ai'))
        listing = self.client.get('/api/tasks/', {'project': self.project.pk})
        rows = listing.data['results'] if isinstance(listing.data, dict) else listing.data
        self.assertTrue(next(t for t in rows if t['id'] == response.data['task_id'])['is_async'])
