"""Stages 3–4: old media links retain project authorization, no disk fallback."""
import io
import json
from pathlib import Path
from unittest.mock import patch

from django.core.files.base import ContentFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, override_settings

from core.artifacts.types import ArtifactType
from core.models import DataFile, QAChart, Task, ServiceContactSetting
from core.serializers import TaskSerializer
from core.services.file_links import adapt_legacy_file_links
from core.tests.test_file_access import FileEndpointFixture


class PrivateMediaClosureTests(FileEndpointFixture):
    def setUp(self):
        super().setUp()
        self.image = DataFile.objects.create(project=self.project, filename='traffic.png',
            file=ContentFile(b'private-image', name='traffic.png'),
            metadata={'artifact_type': ArtifactType.QA_TRAFFIC_LIGHT_PNG, 'quality_method': 'QUADAS2'})
        self.legacy = '/media/' + self.image.file.name
        self.preview = f'/api/files/{self.image.pk}/preview/'

    def test_preview_has_the_same_boundary_as_download_and_rejects_active_content(self):
        for user in [None, self.owner, self.other, self.researcher, self.admin]:
            client = self.login(user) if user else Client()
            expected = 401 if user is None else 200 if user in (self.owner, self.admin) else 404
            for url in [self.preview, self.legacy]:
                with self.subTest(user=getattr(user, 'username', 'anonymous'), url=url):
                    response = client.get(url)
                    self.assertEqual(response.status_code, expected)
                    if expected == 200:
                        self.assertEqual(response['Content-Type'], 'image/png')
                        self.assertTrue(response['Content-Disposition'].startswith('inline'))
                        self.assertEqual(response['Cache-Control'], 'private, no-store')
                        self.assertEqual(b''.join(response.streaming_content), b'private-image')
                    response.close()
        self.image.filename = 'active.svg'
        self.image.save(update_fields=['filename'])
        self.assertEqual(self.login(self.owner).get(self.preview).status_code, 415)
        response = self.login(self.owner).get(self.legacy)
        self.assertEqual(response['Content-Type'], 'image/svg+xml')
        self.assertTrue(response['Content-Disposition'].startswith('attachment'))
        response.close()

    def test_media_never_serves_unregistered_disk_files_even_for_admin_or_debug(self):
        secret = Path(self.datafile.file.storage.location) / 'unregistered.txt'
        secret.write_text('PRIVATE-UNREGISTERED-BYTES')
        for debug in [True, False]:
            with override_settings(DEBUG=debug):
                for user in [self.owner, self.admin]:
                    client = self.login(user)
                    for url in ['/media/unregistered.txt', '/private_media/unregistered.txt',
                                '/workspaces/project_1/logs/private.log', '/private_media', '/workspaces', '/media']:
                        with self.subTest(debug=debug, user=user.username, url=url):
                            response = client.get(url)
                            self.assertEqual(response.status_code, 404)
                            self.assertNotIn(b'PRIVATE-UNREGISTERED-BYTES', response.content)

    def test_legacy_urls_reject_traversal_symlinks_and_missing_files(self):
        client = self.login(self.owner)
        for path in ['../private_media/secret', '%2e%2e/private_media/secret', 'x%5c..%5csecret',
                     '/etc/passwd', 'missing.png']:
            self.assertEqual(client.get('/media/' + path).status_code, 404)
        outside = self.root / 'outside.txt'
        outside.write_text('OUTSIDE')
        local = Path(self.image.file.path)
        local.unlink()
        local.symlink_to(outside)
        self.assertEqual(client.get(self.legacy).status_code, 404)
        self.assertEqual(client.get(self.preview).status_code, 404)
        local.unlink()
        self.assertEqual(client.get(self.legacy).status_code, 404)

    def test_legacy_pdf_retains_head_and_range(self):
        self.datafile.filename = 'paper.pdf'
        self.datafile.save(update_fields=['filename'])
        url = '/media/' + self.datafile.file.name
        response = self.login(self.owner).get(url, HTTP_RANGE='bytes=0-4')
        self.assertEqual(response.status_code, 206)
        self.assertEqual(b''.join(response.streaming_content), b'%PDF-')
        response.close()
        response = self.login(self.owner).head(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b'')
        self.assertEqual(self.login(self.other).head(url).status_code, 404)

    def test_chart_info_and_export_status_use_only_same_project_resource_links(self):
        chart = QAChart.objects.create(project=self.project, quality_method='QUADAS2',
            image_file=self.image, excel_file=self.datafile)
        client = self.login(self.owner)
        info = client.get('/api/qa/chart/', {'project_id': self.project.pk}).json()['data']
        self.assertEqual(info['image_url'], self.preview)
        self.assertEqual(info['traffic_light_image'], self.preview)
        self.assertEqual(info['excel_url'], self.urls[0])
        status = client.get('/api/qa/export/status/', {'project_id': self.project.pk}).json()['data']
        self.assertEqual(status['image_url'], self.preview)
        foreign = DataFile.objects.create(project=self.other_project, filename='foreign.png',
            file=ContentFile(b'foreign', name='foreign.png'))
        chart.image_file = foreign
        chart.excel_file = foreign
        chart.save(update_fields=['image_file', 'excel_file'])
        info = client.get('/api/qa/chart/', {'project_id': self.project.pk}).json()['data']
        self.assertIsNone(info['image_url'])
        self.assertIsNone(info['excel_url'])

    def test_historical_task_links_are_adapted_without_writing_or_fetching_external_urls(self):
        foreign = DataFile.objects.create(project=self.other_project, filename='foreign.png',
            file=ContentFile(b'foreign', name='foreign.png'))
        payload = {'traffic_light_image': 'https://old.example' + self.legacy,
            'proportion_image': '/media/' + foreign.file.name,
            'excel_url': '/media/' + self.datafile.file.name,
            'nested': [{'image_url': '/media/../outside.txt'}],
            'quality_method': 'QUADAS2', 'traffic_light': [{'study': 'preserved'}]}
        task = Task.objects.create(project=self.project, task_type='qa_chart', result=payload,
            logs=json.dumps({'line_count': 3, 'log_file': '/server/secret/log', 'progress_file': '/server/progress'}))
        for user in (self.owner, self.admin):
            data = self.login(user).get(f'/api/tasks/{task.pk}/').json()
            self.assertEqual(data['result']['traffic_light_image'], self.preview)
            self.assertIsNone(data['result']['proportion_image'])
            self.assertIsNone(data['result']['nested'][0]['image_url'])
            self.assertEqual(data['result']['excel_url'], self.urls[0])
            self.assertEqual(data['result']['traffic_light'], payload['traffic_light'])
            self.assertNotIn('/server/', json.dumps(data['log_metadata']))
            self.assertNotIn('/server/', data['logs'])
        task.refresh_from_db()
        self.assertEqual(task.result, payload)
        self.assertEqual(self.login(self.other).get(f'/api/tasks/{task.pk}/').status_code, 404)
        self.assertEqual(adapt_legacy_file_links({'note': 'https://example.org/article'}, self.project.pk),
            {'note': 'https://example.org/article'})

    def test_log_fallback_does_not_reveal_metadata_paths(self):
        task = Task.objects.create(project=self.project, task_type='qa_eval',
            logs=json.dumps({'line_count': 1, 'log_file': '/outside/secret'}))
        result = self.login(self.owner).get(f'/api/tasks/{task.pk}/logs/').json()
        self.assertNotIn('/outside/', result['log_content'])
        self.assertEqual(json.loads(result['log_content'])['line_count'], 1)

    def test_runtime_check_is_read_only_and_refuses_a_public_static_root_overlap(self):
        output = io.StringIO()
        with patch('django.db.backends.utils.CursorWrapper.execute', side_effect=AssertionError('No database access')):
            call_command('check_file_access_runtime', json=True, stdout=output)
        report = json.loads(output.getvalue())
        self.assertTrue(report['application_ok'])
        self.assertEqual(report['nginx'], 'unverified')
        with override_settings(STATIC_ROOT=self.root):
            with self.assertRaises(CommandError):
                call_command('check_file_access_runtime', json=True, stdout=io.StringIO())

    def test_admin_file_widgets_and_legacy_qa_detail_use_guarded_links(self):
        self.admin.is_staff = self.admin.is_superuser = True
        self.admin.save(update_fields=['is_staff', 'is_superuser'])
        client = self.login(self.admin)
        response = client.get(f'/admin/core/datafile/{self.image.pk}/change/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'/api/files/{self.image.pk}/download/')
        self.assertNotContains(response, self.legacy)
        contact = ServiceContactSetting.objects.create(wechat_qr='qr/placeholder.png')
        response = client.get(f'/admin/core/servicecontactsetting/{contact.pk}/change/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '/api/billing/service-contact/qr/')
        self.assertNotContains(response, '/media/qr/placeholder.png')
        response = client.get(f'/admin/core/qafulltextasset/{self.qa_asset.pk}/change/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'/api/qa/fulltext-assets/{self.qa_asset.pk}/download/')
