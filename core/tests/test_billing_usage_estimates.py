"""Fees use probable tokens, independently of the conservative context budget."""
from unittest.mock import patch
from django.test import SimpleTestCase
from core.rescreening.services.ai_billing import estimate_request
from core.rescreening.services.ai_protocol import call_budget


class UsageEstimateTests(SimpleTestCase):
    def test_fulltext_input_and_output_are_not_priced_as_byte_or_maximum_budgets(self):
        prompt = 'Full text evidence for a clinical trial. ' * 1000
        limits = {'context_tokens': 200000, 'model_context_limits': {}, 'output_tokens': 4096}
        config = {'id': 'test', 'provider': 'test', 'is_reasoning': False}
        with patch('core.rescreening.services.ai_billing.get_model_config', return_value=config):
            call = estimate_request('test', prompt, 2, limits)
        self.assertLess(call['input_tokens'], call_budget(prompt, 'test', limits) // 2)
        self.assertEqual(call['output_tokens'], 360)
        self.assertEqual(limits['output_tokens'], 4096)

