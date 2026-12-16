"""AI model catalog compatibility tests."""

from django.test import SimpleTestCase

from core.executors.ai_providers import get_provider
from core.services.ai_models_config import get_model_config, get_models_for_frontend


class AIModelCatalogTests(SimpleTestCase):
    def test_deepseek_v4_flash_is_the_default_model(self):
        providers = {item['id']: item for item in get_models_for_frontend()}
        defaults = [
            item['id']
            for item in providers['deepseek']['sub_models']
            if item['is_default']
        ]

        self.assertEqual(defaults, ['deepseek-v4-flash'])

    def test_deepseek_flash_platform_id_uses_current_provider_model(self):
        config = get_model_config('deepseek-v4-flash')

        self.assertEqual(config['id'], 'deepseek-v4-flash')
        self.assertEqual(config['model'], 'deepseek-flash')

    def test_qwen_catalog_keeps_only_flash_from_37(self):
        providers = {item['id']: item for item in get_models_for_frontend()}
        model_ids = [item['id'] for item in providers['qwen']['sub_models']]

        self.assertEqual(
            model_ids,
            ['qwen3-7-flash', 'qwen3-8-flash', 'qwen4-max'],
        )
        self.assertEqual([m['id'] for m in providers['qwen']['sub_models'] if m['is_default']], ['qwen3-8-flash'])
        self.assertFalse(any(model_id.startswith('qwen3-6-') for model_id in model_ids))

    def test_legacy_qwen36_ids_route_to_corresponding_qwen37_models(self):
        expected = {
            'qwen3-6-flash': ('qwen3-7-flash', 'qwen3.7-flash'),
            'qwen3-6-plus': ('qwen3-7-plus', 'qwen3.7-plus'),
            'qwen3-6-max-preview': ('qwen3-7-max', 'qwen3.7-max'),
        }

        for legacy_id, (config_id, api_model) in expected.items():
            with self.subTest(legacy_id=legacy_id):
                config = get_model_config(legacy_id)
                self.assertEqual(config['id'], config_id)
                self.assertEqual(config['model'], api_model)

    def test_provider_model_names_route_to_platform_model_ids(self):
        expected = {
            'qwen3.7-flash': 'qwen3-7-flash',
            'qwen3.7-plus': 'qwen3-7-plus',
            'qwen3.7-max': 'qwen3-7-max',
        }

        for provider_model, platform_model_id in expected.items():
            with self.subTest(provider_model=provider_model):
                self.assertEqual(get_model_config(provider_model)['id'], platform_model_id)

    def test_provider_receives_billing_identity_fields(self):
        provider = get_provider('qwen3-7-flash')

        self.assertEqual(provider.platform_model_id, 'qwen3-7-flash')
        self.assertEqual(provider.model, 'qwen3.7-flash')
        self.assertEqual(provider.provider_id, 'qwen')
        self.assertEqual(provider.region, 'cn-beijing')
        self.assertEqual(provider.service_tier, 'standard')

    def test_all_frontend_models_expose_thinking_control(self):
        for provider in get_models_for_frontend():
            for model in provider['sub_models']:
                with self.subTest(model_id=model['id']):
                    self.assertTrue(get_model_config(model['id'])['is_reasoning'])

    def test_frontend_exposes_latest_low_cost_doubao_model(self):
        providers = {item['id']: item for item in get_models_for_frontend()}
        models = providers['doubao']['sub_models']

        self.assertEqual(
            [item['id'] for item in models],
            ['doubao-seed-2-1-turbo', 'doubao-seed-2-1-pro'],
        )
        self.assertEqual(
            [item['id'] for item in models if item['is_default']],
            ['doubao-seed-2-1-turbo'],
        )
        self.assertFalse(any(item['id'].startswith('seedance-') for item in models))

    def test_legacy_doubao_ids_route_to_current_low_cost_models(self):
        expected = {
            'doubao-seed-1.8': 'doubao-seed-2-1-turbo-260628',
            'doubao-seed-2.0-lite': 'doubao-seed-2-1-turbo-260628',
            'seedance-1.6-flash': 'doubao-seed-2-1-turbo-260628',
            'seedance-2.0-mini': 'doubao-seed-2-1-turbo-260628',
        }

        for legacy_id, api_model in expected.items():
            with self.subTest(legacy_id=legacy_id):
                self.assertEqual(get_model_config(legacy_id)['model'], api_model)

    def test_empty_provider_key_never_reuses_general_key(self):
        from unittest.mock import patch
        from core.ai.providers import provider_is_configured
        for model_id in ('glm-5-4', 'kimi-k3-1-pro'):
            config = dict(get_model_config(model_id), api_key='')
            with (patch.dict('os.environ', AI_API_KEY='other-vendor'),
                  patch('core.ai.providers.get_model_config', return_value=config),
                  patch('requests.post') as post):
                self.assertFalse(provider_is_configured(model_id))
                with self.assertRaises(ValueError):
                    get_provider(model_id, config=config).generate_text('test')
                post.assert_not_called()

    def test_reasoning_models_preserve_usage_and_only_return_final_answer(self):
        from unittest.mock import patch
        for mid in ('glm-5-3-flash', 'glm-5-4', 'kimi-k3-1-pro'):
            config = dict(get_model_config(mid), api_key='local-test')
            self.assertEqual(get_model_config(config['model'])['id'], mid)
            for thinking in (False, True):
                with self.subTest(mid=mid, thinking=thinking), patch('requests.post') as post:
                    post.return_value.status_code = 200
                    post.return_value.json.return_value = {
                        'id': 'test', 'model': config['model'],
                        'choices': [{'message': {'content': '', 'reasoning_content': 'intermediate'}}],
                        'usage': {'prompt_tokens': 200, 'completion_tokens': 100,
                                  'prompt_tokens_details': {'cached_tokens': 50, 'cache_write_tokens': 10}},
                    }
                    answer, usage = get_provider(mid, config=config, thinking_enabled=thinking).generate_text('test')
                    self.assertIsNone(answer)
                    self.assertEqual(usage['call_details'][0]['cache_read_tokens'], 50)
                    self.assertEqual(usage['call_details'][0]['cache_write_tokens'], 10)
                    payload = post.call_args.kwargs['json']
                    self.assertNotIn('temperature', payload)
                    self.assertEqual(payload['reasoning_effort'], 'high' if thinking else 'low')
                    self.assertEqual(payload.get('thinking'), {'type': 'enabled'} if mid.startswith('glm') else None)
                    self.assertEqual(post.call_args.args[0], config['api_url'].rstrip('/') + '/chat/completions')
