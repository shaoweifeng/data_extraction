from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from core.models import Project


class SessionAuthenticationTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('session-contract', password='test-password')

    def test_missing_session_returns_401_for_current_user_and_project_creation(self):
        client = APIClient()
        for response in (client.get('/api/auth/me/'), client.post('/api/projects/', {'name': 'Should not exist'}, format='json')):
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response['WWW-Authenticate'], 'Session')
            self.assertIn('detail', response.data)
        self.assertFalse(Project.objects.exists())

    def test_expired_session_is_401(self):
        client = APIClient()
        client.force_login(self.user)
        from django.contrib.sessions.models import Session
        Session.objects.all().delete()
        self.assertEqual(client.get('/api/auth/me/').status_code, 401)

    def test_authenticated_missing_csrf_remains_403(self):
        client = APIClient(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.get('/api/auth/me/').status_code, 200)
        response = client.post('/api/projects/', {'name': 'CSRF rejected'}, format='json')
        self.assertEqual(response.status_code, 403)
        self.assertIn('CSRF', str(response.data))
        self.assertFalse(Project.objects.exists())

    def test_project_quota_denial_stays_403_with_reason(self):
        self.user.profile.quota_projects_override = 0
        self.user.profile.save(update_fields=['quota_projects_override'])
        client = APIClient()
        client.force_login(self.user)
        response = client.post('/api/projects/', {'name': 'Quota rejected'}, format='json')
        self.assertEqual(response.status_code, 403)
        self.assertIn('项目上限', str(response.data['detail']))
        self.assertEqual(client.get('/api/auth/me/').status_code, 200)

    def test_authenticated_project_creation_and_new_search_steps(self):
        client = APIClient()
        client.force_login(self.user)
        response = client.post('/api/projects/', {'name': '文献项目创建验证'}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        project = Project.objects.get(pk=response.data['id'])
        self.assertEqual(project.stages.count(), 6)
        self.assertEqual(set(project.stages.get(stage_key='SEARCH').steps.values_list('step_key', flat=True)),
            {'literature_search', 'search_ai'})
        self.assertEqual(client.get(f'/api/projects/{project.pk}/stages/').status_code, 200)
