"""Staged search integration must preserve app boundaries and prevent unmetered AI."""
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db.migrations.loader import MigrationLoader
from django.test import SimpleTestCase, TestCase, RequestFactory
from django.urls import resolve
from rest_framework.test import APIClient

from core.models import Project
from core.operations.middleware import _starts_new_work
from core.research.errors import ResearchError
from core.research.models import LiteratureSearch, ResearchPromptVersion
from core.research.strategy import suggest, annotate_terms


class ResearchRegistrationTests(SimpleTestCase):
    def test_only_search_models_are_registered_alongside_payments(self):
        names = {m.__name__ for m in apps.get_app_config('core').get_models()}
        self.assertTrue({'LiteratureSearch', 'LiteratureRecord', 'SearchStrategy',
                         'ResearchPromptVersion', 'PaymentOrder'}.issubset(names))
        self.assertTrue({'ExtractedEffect', 'MetaAnalysisRun'}.isdisjoint(names))
        loader = MigrationLoader(None)
        leaves = loader.graph.leaf_nodes('core')
        self.assertEqual(len(leaves), 1)
        plan = loader.graph.forwards_plan(leaves[0])
        self.assertIn(('core', '0065_rescreen_mixed_imports'), plan)
        self.assertIn(('core', '0060_paymentorder'),
                      loader.graph.forwards_plan(('core', '0065_rescreen_mixed_imports')))

    def test_search_and_payment_routes_coexist(self):
        self.assertEqual(resolve('/api/research/searches/').func.__module__, 'core.research.api')
        self.assertTrue(resolve('/api/payments/orders/').func.__module__.startswith('core.payments'))
        self.assertTrue(resolve('/api/rescreening/workspace/').func.__module__.startswith('core.rescreening'))

    def test_celery_discovers_search_and_payment_tasks(self):
        from platform_backend.celery import app
        app.loader.import_default_modules()
        self.assertIn('core.research.tasks.search_task', app.tasks)
        self.assertIn('core.payments.reconcile_orders', app.tasks)
        self.assertNotIn('core.research.tasks.analysis_task', app.tasks)

    def test_draining_blocks_new_search_work_but_allows_cancel(self):
        factory = RequestFactory()
        self.assertTrue(_starts_new_work(factory.post('/api/research/searches/')))
        self.assertTrue(_starts_new_work(factory.post('/api/research/strategies/suggest/')))
        self.assertFalse(_starts_new_work(factory.post('/api/research/searches/1/cancel/')))
        self.assertFalse(_starts_new_work(factory.get('/api/research/searches/1/')))
        self.assertTrue(_starts_new_work(factory.post('/api/payments/orders/')))

    @patch('core.ai.providers.get_provider')
    def test_ai_boundary_does_not_fall_back_to_unmetered_calls(self, provider):
        for call in (lambda: suggest('运动与认知'), lambda: annotate_terms(['exercise'])):
            with self.subTest(call=call), self.assertRaises(ResearchError) as caught:
                call()
            self.assertEqual(caught.exception.status, 403)
            self.assertEqual(caught.exception.code, 'search_ai_context_required')
        provider.assert_not_called()


class ResearchBoundaryApiTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('search-boundary-owner')
        self.other = get_user_model().objects.create_user('search-boundary-other')
        self.project = Project.objects.create(name='Search boundary', owner=self.user)
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_prompt_configuration_requires_researcher_and_project_access(self):
        from core.research.prompts import DEFAULTS
        endpoint = '/api/research/prompts/'
        payload = {'project_id': self.project.pk, 'config': DEFAULTS}
        self.assertEqual(self.client.get(endpoint, {'project_id': self.project.pk}).status_code, 403)
        self.assertEqual(self.client.post(endpoint, payload, format='json').status_code, 403)
        self.assertEqual(self.client.post('/api/research/prompts/render/', payload, format='json').status_code, 403)
        self.assertEqual(self.client.post('/api/research/prompts/test/', payload, format='json').status_code, 403)
        self.assertEqual(ResearchPromptVersion.objects.count(), 0)
        self.user.profile.role = 'researcher'
        self.user.profile.save(update_fields=['role'])
        self.assertEqual(self.client.post(endpoint, payload, format='json').status_code, 201)
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get('/api/research/searches/', {'project_id': self.project.pk}).status_code, 403)

    def test_initial_handoff_cannot_use_the_lossy_ris_path(self):
        run = LiteratureSearch.objects.create(project=self.project, source='pubmed', query='asthma',
                                             status='completed', retrieved=1, total=1)
        with patch('core.screening.services.import_service.create_add_import') as create:
            response = self.client.post(f'/api/research/searches/{run.pk}/export/', {}, format='json')
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['code'], 'search_record_count_mismatch')
        create.assert_not_called()
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.post(f'/api/research/searches/{run.pk}/export/', {}, format='json').status_code, 404)

    def test_project_deletion_cascades_search_records_without_affecting_other_projects(self):
        from core.research.models import LiteratureRecord
        run = LiteratureSearch.objects.create(project=self.project, source='pubmed', query='asthma')
        LiteratureRecord.objects.create(search=run, identifier='1', title='Example')
        other_project = Project.objects.create(name='Other project', owner=self.other)
        self.project.delete()
        self.assertFalse(LiteratureSearch.objects.exists())
        self.assertFalse(LiteratureRecord.objects.exists())
        self.assertTrue(Project.objects.filter(pk=other_project.pk).exists())


class ResearchWorkspaceMetadataTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('search-ui-owner')
        self.project = Project.objects.create(name='检索界面适配', owner=self.user)
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_active_run_is_returned_even_on_an_older_history_page(self):
        for _ in range(3):
            LiteratureSearch.objects.create(project=self.project, source='pubmed', query='asthma', status='completed')
        active = LiteratureSearch.objects.create(project=self.project, source='pubmed', query='asthma', status='running')
        other = get_user_model().objects.create_user('search-ui-other')
        other_project = Project.objects.create(name='另一个项目', owner=other)
        LiteratureSearch.objects.create(project=other_project, source='pubmed', query='private', status='running')
        response = self.client.get('/api/research/searches/', {'project_id':self.project.pk, 'page':2, 'page_size':2})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(active.pk, [row['id'] for row in response.data['items']])
        self.assertEqual(response.data['active_run']['id'], active.pk)
        self.assertEqual(self.client.get('/api/research/searches/', {'project_id':other_project.pk}).status_code, 403)

    def test_screening_batch_status_is_visible_without_exposing_raw_records(self):
        from core.screening.models import ScreeningCorpus, ReferenceImportBatch
        corpus = ScreeningCorpus.objects.create(project=self.project)
        batch = ReferenceImportBatch.objects.create(project=self.project, corpus=corpus, operation='add',
            status='failed', base_revision=0, target_revision=1)
        run = LiteratureSearch.objects.create(project=self.project, source='pubmed', query='asthma', status='completed', screening_batch=batch)
        response = self.client.get('/api/research/searches/', {'project_id':self.project.pk})
        self.assertEqual(response.data['items'][0]['screening_batch_status'], 'failed')
        self.assertEqual(response.data['items'][0]['screening_batch_id'], batch.pk)
        self.assertIsNone(response.data['active_run'])
        detail = self.client.get(f'/api/research/searches/{run.pk}/')
        self.assertEqual(detail.data['screening_batch_status'], 'failed')
        self.assertNotIn('raw', detail.data)
