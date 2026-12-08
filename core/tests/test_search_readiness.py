"""Deployment diagnostics remain read-only and never expose configuration secrets."""
import io
import json
from unittest.mock import Mock, patch
from django.core.management import call_command, CommandError
from django.test import TestCase, override_settings
from core.management.commands.check_search_runtime import check_search_runtime, REQUIRED_TASKS
from core.research.models import LiteratureSearch, ResearchAICall
from core.models_billing import CreditTransaction
from core.models import Task


@override_settings(MODEL_WEIGHTED_BILLING_ENABLED=True,CREDIT_BATCH_LEDGER_ENABLED=True,BILLING_RESERVATION_ENABLED=True)
class SearchReadinessTests(TestCase):
    def setUp(self):
        self.redis = Mock(ping=Mock(return_value=True))
        mocks = [patch('core.management.commands.check_search_runtime.provider_is_configured',return_value=True),
                 patch('core.management.commands.check_search_runtime.concurrency_service._get_redis',return_value=self.redis)]
        for mock in mocks: mock.start(); self.addCleanup(mock.stop)

    def test_success_creates_no_business_or_billing_rows_and_no_provider_call(self):
        before = [model.objects.count() for model in (Task,LiteratureSearch,ResearchAICall,CreditTransaction)]
        with patch('core.ai.providers.get_provider') as provider:
            result = check_search_runtime()
        self.assertTrue(result['ok'],result)
        self.assertEqual(before,[model.objects.count() for model in (Task,LiteratureSearch,ResearchAICall,CreditTransaction)])
        provider.assert_not_called()
        output=io.StringIO();call_command('check_search_runtime','--json',stdout=output)
        self.assertFalse(json.loads(output.getvalue())['provider_called'])

    @override_settings(BILLING_RESERVATION_ENABLED=False)
    def test_missing_required_billing_flag_exits_nonzero(self):
        result=check_search_runtime()
        self.assertFalse(next(row for row in result['checks'] if row['name']=='billing')['ok'])
        with self.assertRaises(CommandError):call_command('check_search_runtime',stdout=io.StringIO())

    def test_redis_errors_hide_connection_secrets(self):
        self.redis.ping.side_effect=RuntimeError('redis://secret-password@example.invalid/0')
        result=check_search_runtime()
        self.assertFalse(result['ok']);self.assertNotIn('secret-password',json.dumps(result))

    def test_worker_registration_requires_every_responding_worker_to_have_latest_tasks(self):
        with patch('platform_backend.celery.app.control.inspect') as inspect, patch('platform_backend.celery.app.connection_for_read'):
            inspect.return_value.registered.return_value={'new':list(REQUIRED_TASKS),'old':['core.executors.celery_tasks.execute_async_step']}
            self.assertFalse(check_search_runtime(workers=True)['ok'])
            inspect.return_value.registered.return_value={'new':list(REQUIRED_TASKS)}
            self.assertTrue(check_search_runtime(workers=True)['ok'])
