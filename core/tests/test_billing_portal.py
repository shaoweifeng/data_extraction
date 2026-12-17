from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.test.utils import CaptureQueriesContext
from django.db import connection
from django.utils import timezone

from core.models_billing import (
    CreditAccount,
    ModelBillingRate,
    ModelUsageDetail,
    PlanPriceVersion,
    TokenUsageLog,
    UserPlanEntitlement,
)
from core.services.credit_ledger_service import consume_batch_credits, grant_batch_credits


User = get_user_model()


class BillingPortalApiTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('portal-user', password='pw')
        self.other = User.objects.create_user('other-user', password='pw')
        self.client = Client()
        self.client.force_login(self.user)
        grant_batch_credits(
            self.user,
            100,
            batch_type='WELCOME',
            batch_key='portal:welcome',
            expires_at=timezone.now() + timedelta(days=30),
        )
        grant_batch_credits(
            self.other,
            999,
            batch_type='WELCOME',
            batch_key='other:welcome',
        )

    def test_batches_are_paginated_and_isolated_by_user(self):
        response = self.client.get('/api/billing/batches/', {'page': 1, 'page_size': 10})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['count'], 1)
        self.assertEqual(data['results'][0]['granted_amount'], 100)
        self.assertNotIn('other:welcome', str(data))

    def test_plans_include_current_and_scheduled_entitlement(self):
        version = PlanPriceVersion.objects.get(
            plan__code='PLUS', version='personal-v1-2026-10-13', status='published',
        )
        starts = timezone.now() + timedelta(days=5)
        UserPlanEntitlement.objects.create(
            user=self.user,
            price_version=version,
            status='scheduled',
            starts_at=starts,
            expires_at=starts + timedelta(days=30),
        )

        response = self.client.get('/api/billing/plans/')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['current']['plan_code'], 'FREE')
        self.assertEqual(data['scheduled'][0]['plan_code'], 'PLUS')
        self.assertEqual({row['plan_code'] for row in data['plans']}, {'LITE', 'PLUS', 'PRO'})
        storage = {row['plan_code']: row['storage_limit_mb'] for row in data['plans']}
        self.assertEqual(len(data['plans']), 3)
        prices = {row['plan_code']: Decimal(row['monthly_price_cny']) for row in data['plans']}
        self.assertEqual(prices, {'LITE': 199, 'PLUS': 399, 'PRO': 699})
        self.assertEqual(storage, {'LITE': 3072, 'PLUS': 5120, 'PRO': 10240})
        for row in data['plans']:
            self.assertEqual(row['project_limit'] * 1024, row['storage_limit_mb'])

    def test_price_release_is_idempotent_and_delists_test_product(self):
        from importlib import import_module
        from types import SimpleNamespace
        from django.apps import apps
        from core.models_billing import AddonProduct
        from core.management.commands.payment_test_product import PRODUCT_CODE
        from core.payments.services import create_order
        from core.payments.alipay import PaymentError
        from django.core.management import call_command
        from io import StringIO

        call_command('payment_test_product', stdout=StringIO())
        test_product = AddonProduct.objects.get(code=PRODUCT_CODE)
        version = test_product.versions.get()
        migration = import_module('core.migrations.0072_reduce_plan_prices_and_delist_test')
        for _ in range(2):
            migration.publish(apps, SimpleNamespace(connection=connection))
        test_product.refresh_from_db()
        self.assertFalse(test_product.is_active)
        self.assertEqual(PlanPriceVersion.objects.filter(is_listed=True, status='published', plan__is_active=True).count(), 3)
        self.assertEqual(test_product.versions.count(), 1)
        with self.assertRaises(PaymentError):
            create_order(self.user, 'addon', version.pk, 'disabled-test-product-12345')

    def test_transaction_usage_exposes_model_tokens_but_not_internal_cost(self):
        transaction = consume_batch_credits(
            self.user,
            4,
            idempotency_key='portal:consume',
            note='AI 初筛',
        )
        log = TokenUsageLog.objects.create(
            user=self.user,
            model='qwen3-7-plus',
            prompt_tokens=2000,
            completion_tokens=200,
            total_tokens=2200,
            credits_consumed=4,
            pricing_version='credit-v2-2026-10-14',
            transaction=transaction,
            usage_breakdown={'large': 'x' * 1200000},
        )
        rate = ModelBillingRate.objects.get(
            version='credit-v2-2026-10-14',
            model_id='qwen3-7-plus',
        )
        ModelUsageDetail.objects.create(
            usage_log=log,
            user=self.user,
            call_index=1,
            provider='qwen',
            region='cn-beijing',
            service_tier='standard',
            model_id='qwen3-7-plus',
            provider_model='qwen3.7-plus',
            context_tokens=2000,
            input_tokens=2000,
            output_tokens=200,
            rate=rate,
            estimated_cost_cny=Decimal('0.00560000'),
            raw_credits=Decimal('3.500000'),
            raw_payload={'large': 'x' * 1200000},
        )
        ModelUsageDetail.objects.create(
            usage_log=log, user=self.user, call_index=2,
            provider='qwen', model_id='qwen3-7-plus', raw_credits=Decimal('0.500000'),
        )
        ModelUsageDetail.objects.create(
            usage_log=log, user=self.user, call_index=3,
            provider='unknown', model_id='unconfigured-model', raw_credits=None,
        )

        with CaptureQueriesContext(connection) as queries:
            response = self.client.get('/api/billing/transactions/')

        self.assertEqual(response.status_code, 200)
        item = next(row for row in response.json()['results'] if row['id'] == transaction.pk)
        model = next(row for row in item['usage'][0]['models'] if row['model_id'] == 'qwen3-7-plus')
        self.assertEqual(model['model_id'], 'qwen3-7-plus')
        self.assertEqual(model['raw_credits'], '4.000000')
        self.assertEqual(model['calls'], 2)
        unknown = next(row for row in item['usage'][0]['models'] if row['model_id'] == 'unconfigured-model')
        self.assertEqual(unknown['raw_credits'], '0')
        self.assertEqual(unknown['model_name'], 'unconfigured-model')
        usage_queries = [row['sql'] for row in queries if 'FROM "plat_tokenusagelog"' in row['sql']]
        self.assertEqual(len(usage_queries), 1)
        self.assertNotIn('ORDER BY', usage_queries[0])
        self.assertNotIn('usage_breakdown', usage_queries[0])
        self.assertNotIn('metadata', usage_queries[0])
        detail_queries = [row['sql'] for row in queries if 'FROM "plat_model_usage_detail"' in row['sql']]
        self.assertEqual(len(detail_queries), 1)
        self.assertIn('SUM(', detail_queries[0])
        self.assertNotIn('raw_payload', detail_queries[0])
        self.assertNotIn('estimated_cost_cny', str(item))
        self.assertNotIn('input_tokens', str(item))
        self.assertNotIn('output_tokens', str(item))
        self.assertNotIn('total_tokens', str(item))

    def test_billing_endpoints_require_authentication(self):
        anonymous = Client()
        for path in (
            '/api/billing/balance/', '/api/billing/plans/',
            '/api/billing/batches/', '/api/billing/transactions/',
        ):
            self.assertEqual(anonymous.get(path).status_code, 401)
