"""Offline replay of real token measurements and fixed-cap ledger protection."""
import json
import math
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings

from core.ai.billing_calculator import RateSnapshot, calculate_task_pricing
from core.models import Project, Task
from core.models_billing import CreditAccount, CreditReservation
from core.services.billing_estimate_service import estimate_model_credits
from core.services.screening_estimate_profile import model_workload
from core.services.credit_ledger_service import (
    CreditLedgerError, grant_batch_credits, reserve_credits, settle_reservation,
    extend_reservation, account_reconciliation,
)

FIXTURE = json.loads((Path(__file__).parent/'fixtures/screening_usage_v2.json').read_text())
MODELS = ['deepseek-v4-flash', 'qwen3-7-flash']


def rates():
    result = []
    for supplied in FIXTURE['rates']:
        row = dict(supplied)
        for key in ('input_cny_per_million', 'output_cny_per_million',
                    'cache_read_cny_per_million', 'cache_write_cny_per_million'):
            row[key] = Decimal(row[key])
        result.append(RateSnapshot(**row))
    return result


def workload(rows, **kwargs):
    return {'character_samples': [row['characters'] for row in rows],
            'shared_prefix_characters': FIXTURE['prefix_characters'],
            'field_count': FIXTURE['field_count'], 'thinking': False, **kwargs}


@override_settings(MODEL_WEIGHTED_BILLING_PRICING_VERSION=FIXTURE['pricing_version'],
                   BILLING_RESERVATION_ENABLED=True)
class ScreeningEstimateReplayTests(SimpleTestCase):
    def estimate(self, selected, rows, **kwargs):
        with patch('core.services.billing_estimate_service._rate_snapshots', return_value=rates()):
            return estimate_model_credits(len(rows), selected, workload=workload(rows, **kwargs))

    def test_paired_live_usage_is_near_expected_cost_not_twice_the_charge(self):
        rows = [row for row in FIXTURE['rows'] if all(m in row['usage'] for m in MODELS)]
        self.assertEqual(len(rows), 37)
        for model in MODELS:
            quote = self.estimate([model], rows)
            measured = calculate_task_pricing([{'model_id': model, **row['usage'][model]}
                for row in rows], rates(), pricing_version=FIXTURE['pricing_version'])
            self.assertEqual(measured['unknown_calls'], [])
            actual = measured['task_credits']
            self.assertLessEqual(abs(quote['expected_credits'] - actual), max(2, actual * .10))
            self.assertLessEqual(quote['reserve_credits'], math.ceil(actual * 1.25))
            self.assertGreaterEqual(quote['reserve_credits'], quote['expected_credits'])
            self.assertEqual(quote['overage_policy'], 'platform_covers_above_hold')

    def test_qwen_additional_thirteen_records_also_have_reasonable_estimates(self):
        rows = FIXTURE['rows'][37:]
        self.assertEqual(len(rows), 13)
        quote = self.estimate(['qwen3-7-flash'], rows)
        actual = calculate_task_pricing([{'model_id': 'qwen3-7-flash',
            **row['usage']['qwen3-7-flash']} for row in rows], rates(),
            pricing_version=FIXTURE['pricing_version'])['task_credits']
        self.assertLessEqual(abs(quote['expected_credits'] - actual), 1)

    def test_cache_expectation_depends_on_reusable_prefix_and_task_size(self):
        row = [FIXTURE['rows'][0]]
        one = self.estimate([MODELS[0]], row)
        batch = self.estimate([MODELS[0]], row * 50)
        no_prefix = self.estimate([MODELS[0]], row * 50,
            shared_prefix_characters={'cjk': 0, 'other': 0})
        self.assertEqual(one['models'][0]['expected_cache_read_tokens'], 0)
        self.assertGreater(batch['models'][0]['expected_cache_read_tokens'], 0)
        self.assertEqual(no_prefix['models'][0]['expected_cache_read_tokens'], 0)
        self.assertGreater(no_prefix['expected_credits'], batch['expected_credits'])
        # A model without cache measurements gets no invented discount.
        calls = model_workload('glm-5-3-flash', workload(row), 50)
        self.assertEqual(calls[0]['cache_read_tokens'], 0)

    def test_context_tiers_are_priced_per_sample_instead_of_at_the_mean_length(self):
        rows = [{'characters': {'cjk': 0, 'other': 4000}},
                {'characters': {'cjk': 0, 'other': 200000}}]
        quote = self.estimate(['qwen3-7-flash'], rows, field_count=0)
        self.assertEqual(quote['expected_credits'], 15)

    def test_field_count_and_thinking_change_expected_output_not_provider_max_tokens(self):
        rows = [FIXTURE['rows'][0]]
        plain = self.estimate([MODELS[0]], rows, field_count=0)
        fields = self.estimate([MODELS[0]], rows, field_count=3)
        thinking = self.estimate([MODELS[0]], rows, thinking=True)
        self.assertEqual(plain['models'][0]['expected_output_tokens'], 80)
        self.assertEqual(fields['models'][0]['expected_output_tokens'], 230)
        self.assertGreater(thinking['expected_credits'], fields['expected_credits'])
        self.assertLess(thinking['models'][0]['expected_output_tokens'], 4000)


class ScreeningFixedCapTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('screen-cap-user')
        self.project = Project.objects.create(name='Cap test', owner=self.user)
        self.task = Task.objects.create(project=self.project, task_type='ai_screen', created_by=self.user)
        grant_batch_credits(self.user, 500, batch_type='WELCOME', batch_key='cap:grant')

    def test_balance_endpoint_does_not_require_an_estimation_context(self):
        self.client.force_login(self.user)
        response = self.client.get('/api/billing/balance/')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['balance'], 500)

    def test_insufficient_initial_balance_does_not_leave_a_partial_hold(self):
        with self.assertRaises(CreditLedgerError):
            reserve_credits(self.user, 600, task=self.task, idempotency_key='cap:insufficient',
                pricing_version='test', user_charge_cap=600)
        self.user.credit_account.refresh_from_db()
        self.assertEqual(self.user.credit_account.balance, 500)
        self.assertFalse(CreditReservation.objects.exists())
        self.assertEqual(account_reconciliation(self.user.credit_account)['difference'], 0)

    def reserve(self, key='cap:hold', **kwargs):
        return reserve_credits(self.user, 100, task=self.task,
            idempotency_key=key, pricing_version='test', user_charge_cap=100,
            estimate_snapshot={'expected_credits': 90}, **kwargs)

    def test_overestimate_returns_unused_hold_and_preserves_audit_snapshot(self):
        hold = self.reserve()
        settle_reservation(hold, 75)
        hold.refresh_from_db()
        self.user.credit_account.refresh_from_db()
        self.assertEqual(self.user.credit_account.balance, 425)
        self.assertEqual(hold.settled_credits, 75)
        self.assertEqual(hold.estimate_snapshot['expected_credits'], 90)
        self.assertEqual(account_reconciliation(self.user.credit_account)['difference'], 0)

    def test_excess_never_takes_other_balance_or_another_tasks_hold(self):
        hold = self.reserve()
        other = reserve_credits(self.user, 50, task=None,
            idempotency_key='cap:other', pricing_version='test')
        txn = settle_reservation(hold, 180)
        hold.refresh_from_db(); other.refresh_from_db()
        self.user.credit_account.refresh_from_db()
        self.assertEqual(txn.amount, -100)
        self.assertEqual(self.user.credit_account.balance, 350)
        self.assertEqual(hold.actual_credits, 180)
        self.assertEqual(hold.platform_covered_credits, 80)
        self.assertEqual(other.reserved_credits, 50)
        self.assertEqual(other.status, 'reserved')
        self.assertEqual(account_reconciliation(self.user.credit_account)['difference'], 0)
        # Idempotent settlement cannot double-charge the capped amount.
        self.assertEqual(settle_reservation(hold, 180).pk, txn.pk)
        self.assertEqual(CreditReservation.objects.filter(task=self.task).count(), 1)

    def test_no_spare_balance_still_settles_without_negative_balance(self):
        # Leave exactly the task hold available using another independent hold.
        reserve_credits(self.user, 400, task=None, idempotency_key='cap:all-other', pricing_version='test')
        hold = self.reserve()
        settle_reservation(hold, 1000)
        hold.refresh_from_db(); self.user.credit_account.refresh_from_db()
        self.assertEqual(self.user.credit_account.balance, 0)
        self.assertEqual(hold.settled_credits, 100)
        self.assertEqual(hold.platform_covered_credits, 900)
        self.assertEqual(account_reconciliation(self.user.credit_account)['difference'], 0)

    def test_retry_reuses_original_hold_without_raising_the_cap(self):
        hold = self.reserve()
        again = reserve_credits(self.user, 150, task=self.task, idempotency_key='cap:hold',
            pricing_version='test', user_charge_cap=150, estimate_snapshot={'expected_credits': 140})
        self.assertEqual(again.pk, hold.pk)
        self.assertEqual(again.user_charge_cap, 100)
        self.assertEqual(again.estimate_snapshot['expected_credits'], 90)
        self.user.credit_account.refresh_from_db()
        self.assertEqual(self.user.credit_account.balance, 400)
        with self.assertRaises(CreditLedgerError):
            extend_reservation(again, 200)
