"""Real MySQL row-lock checks. The opt-in settings use no business DB credentials."""
import copy
import tempfile
from pathlib import Path
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from unittest import skipUnless
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection
from django.test import TransactionTestCase, override_settings
from core.models import Project
from core.models_billing import CreditTransaction, ModelBillingRate
from core.research.ai import execute_ai
from core.research.errors import ResearchError
from core.research.models import LiteratureSearch, LiteratureRecord, ResearchAICall, SearchResourceLock
from core.research.runtime import create_search, claim_search, persist_page
from core.research.search import parse_pubmed
from core.services.credit_ledger_service import grant_batch_credits
from core.tests.test_search_metadata import PUBMED_XML
from core.tests.test_search_runtime import usage


@skipUnless(connection.vendor == 'mysql', '检索行锁验收需要独立 MySQL 测试实例')
@override_settings(MODEL_WEIGHTED_BILLING_ENABLED=True, CREDIT_BATCH_LEDGER_ENABLED=True,
                   BILLING_RESERVATION_ENABLED=True)
class SearchMySQLConcurrencyTests(TransactionTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='search-mysql-public-tasks-')
        self.addCleanup(directory.cleanup)
        paths = override_settings(BASE_DIR=Path(directory.name), MEDIA_ROOT=Path(directory.name)/'media')
        paths.enable(); self.addCleanup(paths.disable)
        self.user = get_user_model().objects.create_user('search-mysql-owner')
        self.projects = [Project.objects.create(name=f'检索并发 {i}', owner=self.user) for i in range(2)]
        from core.services.project_service import initialize_project
        for project in self.projects:
            initialize_project(project, self.user)
        for key in ('admission', 'storage', 'ai-admission'):
            SearchResourceLock.objects.get_or_create(key=key)

    def thread(self, project_id, operation):
        close_old_connections()
        try:
            user = get_user_model().objects.get(pk=self.user.pk)
            project = Project.objects.get(pk=project_id)
            return operation(user, project)
        except ResearchError as exc:
            return exc.code, exc.status
        finally:
            close_old_connections()

    def race(self, project_ids, operation):
        barrier = Barrier(2)
        def job(project_id):
            barrier.wait(timeout=10)
            return self.thread(project_id, operation)
        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(job, project_ids))

    def create(self, user, project):
        return create_search(project=project, user=user, source='pubmed', query='asthma', limit=0,
                             provenance={}, strategy_snapshot={}).pk

    def test_same_project_cannot_create_two_active_searches(self):
        outcomes = self.race([self.projects[0].pk]*2, self.create)
        self.assertEqual(sum(isinstance(result, int) for result in outcomes), 1)
        self.assertEqual(LiteratureSearch.objects.count(), 1)
        self.assertIn(('invalid_input', 409), outcomes)

    @override_settings(LITERATURE_SEARCH_GLOBAL_PENDING=1)
    def test_global_queue_admission_is_atomic_across_projects(self):
        outcomes = self.race([p.pk for p in self.projects], self.create)
        self.assertEqual(sum(isinstance(result, int) for result in outcomes), 1)
        self.assertIn(('search_queue_full', 429), outcomes)
        self.assertEqual(LiteratureSearch.objects.count(), 1)

    def test_simultaneous_page_commits_cannot_exceed_owner_storage_quota(self):
        self.user.profile.quota_storage_mb_override = 1
        self.user.profile.save(update_fields=['quota_storage_mb_override'])
        runs = [create_search(project=p, user=self.user, source='pubmed', query='asthma', limit=0,
                provenance={}, strategy_snapshot={}) for p in self.projects]
        runs = [claim_search(row.pk)[0] for row in runs]
        rows = parse_pubmed(PUBMED_XML)
        rows[0]['raw']['padding'] = 'x'*600000
        by_project = {row.project_id: row.pk for row in runs}
        def append(user, project):
            row = LiteratureSearch.objects.select_related('project').get(pk=by_project[project.pk])
            row.total = 1
            persist_page(row, copy.deepcopy(rows))
            return row.pk
        outcomes = self.race(list(by_project), append)
        self.assertEqual(sum(isinstance(result, int) for result in outcomes), 1)
        self.assertIn(('storage_quota_exceeded', 413), outcomes)
        self.assertEqual(LiteratureRecord.objects.count(), 1)
        self.assertLessEqual(SearchResourceLock.objects.get(pk='storage').used_bytes, 1024*1024)

    def test_simultaneous_ai_replay_calls_provider_and_charges_only_once(self):
        grant_batch_credits(self.user, 10000, batch_type='manual', batch_key='search-race-funds')
        ModelBillingRate.objects.filter(version=settings.MODEL_WEIGHTED_BILLING_PRICING_VERSION).delete()
        ModelBillingRate.objects.create(rate_key='search-race-rate', version=settings.MODEL_WEIGHTED_BILLING_PRICING_VERSION,
            status='published', provider='deepseek', region='global', service_tier='standard',
            model_id='deepseek-v4-flash', provider_model='deepseek-flash', input_cny_per_million=1,
            output_cny_per_million=2, cache_read_cny_per_million=1, cache_write_cny_per_million=1)
        entered, release = Event(), Event()
        def provider(*args):
            entered.set()
            if not release.wait(15): raise RuntimeError('测试未释放 Provider')
            return '{"exercise":"运动"}', usage()
        def operation(user, project):
            return execute_ai(user=user, project=project, action='annotate', payload={'terms':['exercise']},
                operation_snapshot={'payload': {'terms': ['exercise']}}, request_key='same-request')
        with patch('core.research.ai.provider_is_configured', return_value=True), \
             patch('core.research.ai.slots.try_acquire', return_value=True), \
             patch('core.research.ai.slots.release'), \
             patch('core.executors.celery_tasks.execute_async_step.apply_async', return_value=SimpleNamespace(id='mysql-test-worker')) as dispatch, \
             patch('core.research.ai._invoke_provider', side_effect=provider) as called:
            accepted = self.race([self.projects[0].pk]*2, operation)
            self.assertEqual(accepted[0]['call_id'], accepted[1]['call_id'])
            dispatch.assert_called_once()
            from core.executors.celery_tasks import execute_async_step
            def execute(user, project):
                return execute_async_step.run(accepted[0]['task_id'], 'search_ai', project.pk)
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(self.thread, self.projects[0].pk, execute)
                try:
                    self.assertTrue(entered.wait(10))
                    second = pool.submit(self.thread, self.projects[0].pk, operation).result(timeout=10)
                    self.assertEqual(second['call_id'], accepted[0]['call_id'])
                    duplicate = pool.submit(self.thread, self.projects[0].pk, execute).result(timeout=10)
                    self.assertFalse(duplicate)
                finally: release.set()
                response = first.result(timeout=15)
        self.assertTrue(response)
        self.assertEqual(called.call_count, 1)
        self.assertEqual(ResearchAICall.objects.get().status, 'completed')
        self.assertEqual(CreditTransaction.objects.filter(txn_type='consume').count(), 1)
