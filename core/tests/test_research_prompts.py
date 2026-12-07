import copy
from unittest.mock import patch, Mock
from django.test import SimpleTestCase, TestCase
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient
from core.models import Project
from core.research.prompts import DEFAULTS, validate_config, render_prompt
from core.research.strategy import suggest, mesh_lookup
from core.research.errors import ResearchError
from django.core.cache import cache

class PromptTests(SimpleTestCase):
    def test_config_limits_and_fixed_contract(self):
        config=copy.deepcopy(DEFAULTS);config['free_limit']=3;config['mesh_limit']=0
        prompt=render_prompt('运动影响认知',None,config)
        self.assertIn('1–3',prompt);self.assertIn('0–0',prompt);self.assertIn('JSON',prompt)
        for field,value in [('free_limit',True),('mesh_limit',11),('topic_prompt','short')]:
            with self.subTest(field=field),self.assertRaises(ResearchError):validate_config({**DEFAULTS,field:value})

    @patch('core.ai.providers.get_provider')
    def test_debug_retains_invalid_raw_output_without_saving(self,factory):
        factory.return_value=Mock(api_key='x',model='mock')
        factory.return_value._call_api.return_value=('not json',{'total':1})
        result=suggest('运动影响认知',debug=True)
        self.assertEqual(result['raw_output'],'not json')
        self.assertTrue(result['parse_error']);self.assertIn('rendered_prompt',result)
        with self.assertRaises(ResearchError):suggest('运动影响认知')

    @patch('core.research.strategy.requests.get')
    def test_exact_health_is_not_lost_in_first_fifteen_related_results(self,get):
        cache.clear()
        official={'label':'Health','resource':'http://id.nlm.nih.gov/mesh/D006262'}
        related=[{'label':f'Related {i}','resource':f'http://id.nlm.nih.gov/mesh/D{i+100:06d}'} for i in range(15)]
        get.side_effect=[Mock(json=lambda:[official]),Mock(json=lambda:related)]
        rows=mesh_lookup('Health')
        self.assertEqual(rows[0]['text'],'Health')
        self.assertEqual(get.call_args_list[0].kwargs['params']['match'],'exact')
        self.assertEqual(len(rows),16)

class PromptApiTests(TestCase):
    def setUp(self):
        self.user=get_user_model().objects.create_user('prompt-owner')
        self.other=get_user_model().objects.create_user('prompt-other')
        self.project=Project.objects.create(name='Prompts',owner=self.user)
        self.client=APIClient();self.client.force_authenticate(self.user)

    def test_versions_roundtrip_and_isolation(self):
        url='/api/research/prompts/'
        self.assertEqual(self.client.get(url,{'project_id':self.project.pk}).data['versions'],[])
        r=self.client.post(url,{'project_id':self.project.pk,'config':DEFAULTS},format='json')
        self.assertEqual(r.status_code,201,r.data)
        config={**DEFAULTS,'free_limit':4}
        r=self.client.post(url,{'project_id':self.project.pk,'config':config},format='json')
        data=self.client.get(url,{'project_id':self.project.pk}).data
        self.assertEqual(len(data['versions']),2)
        self.assertEqual(data['versions'][0]['config']['free_limit'],4)
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(url,{'project_id':self.project.pk}).status_code,403)

    @patch('core.research.strategy.suggest')
    def test_active_config_is_used_for_normal_generation(self,generate):
        self.client.post('/api/research/prompts/',{'project_id':self.project.pk,'config':DEFAULTS},format='json')
        generate.return_value={'groups':[]}
        r=self.client.post('/api/research/strategies/suggest-group/',{'project_id':self.project.pk,'concept':'健康'},format='json')
        self.assertEqual(r.status_code,200)
        self.assertEqual(generate.call_args.kwargs['config'],DEFAULTS)
        self.assertIsNotNone(r.data['prompt_revision'])

    @patch('core.research.strategy.suggest')
    def test_draft_debug_does_not_activate_or_save_config(self,generate):
        from core.research.models import ResearchPromptVersion
        generate.return_value={'groups':[],'raw_output':'{}'}
        data={'project_id':self.project.pk,'mode':'concept','topic':'','concept':'健康','config':DEFAULTS}
        r=self.client.post('/api/research/prompts/test/',data,format='json')
        self.assertEqual(r.status_code,200,r.data)
        self.assertEqual(ResearchPromptVersion.objects.count(),0)
        self.assertTrue(generate.call_args.kwargs['debug'])
        self.client.force_authenticate(self.other)
        r=self.client.post('/api/research/prompts/test/',data,format='json')
        self.assertEqual(r.status_code,403)
        self.assertEqual(generate.call_count,1)
