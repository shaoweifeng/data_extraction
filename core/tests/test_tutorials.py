"""Tutorial catalog publication, administrative uploads and stream permissions."""
import io
import struct
import tempfile
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from core.tutorials.models import Tutorial, TutorialCategory
from core.tutorials.validators import validate_video, validate_cover
from core.tutorials.admin import TutorialForm


def mp4():
    # A structural fixture for range/validation tests, not a decodable recording.
    return b''.join(struct.pack('>I4s', 12, kind) + b'test' for kind in (b'ftyp', b'moov', b'mdat'))


def video(name='lesson.mp4'):
    return SimpleUploadedFile(name, mp4(), content_type='video/mp4')


class TutorialTests(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='tutorial-tests-')
        self.addCleanup(self.temp.cleanup)
        self.override = override_settings(TUTORIAL_STORAGE_ROOT=self.temp.name,
                                          TUTORIAL_NGINX_ACCEL=False, ALLOWED_HOSTS=['testserver'])
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.category = TutorialCategory.objects.create(name='Tutorial tests')
        self.draft = Tutorial.objects.create(title='草稿教程', category=self.category, video=video())
        self.lesson = Tutorial.objects.create(title='检索入门', category=self.category, feature='SEARCH', video=video(), published=True)
        self.admin = get_user_model().objects.create_superuser('tutorial-admin', 'admin@example.com', 'pass')
        self.user = get_user_model().objects.create_user('tutorial-user', password='pass', is_staff=True)

    def test_public_catalog_filters_pagination_and_unpublished_visibility(self):
        for index in range(14):
            Tutorial.objects.create(title=f'筛选教程 {index}', category=self.category, feature='SCREEN_1', video=self.lesson.video.name, published=True)
        result = self.client.get('/api/tutorials/').json()
        self.assertEqual(result['total'], 15)
        self.assertEqual(len(result['items']), 12)
        self.assertNotIn(self.draft.pk, [i['id'] for i in result['items']])
        self.assertEqual(self.client.get('/api/tutorials/', {'page': 2}).json()['page'], 2)
        self.assertEqual(self.client.get('/api/tutorials/', {'q': '检索', 'feature': 'SEARCH'}).json()['total'], 1)
        self.assertEqual(self.client.get('/api/tutorials/', {'category': self.category.pk}).json()['total'], 15)
        self.assertEqual(self.client.get('/api/tutorials/', {'category': 'bad'}).status_code, 400)
        self.assertEqual(self.client.get('/api/tutorials/', {'page': 'bad'}).status_code, 400)
        self.lesson.published = False
        self.lesson.save()
        self.assertEqual(self.client.get(f'/api/tutorials/{self.lesson.pk}/').status_code, 404)
        self.assertEqual(self.client.get(f'/api/tutorials/{self.lesson.pk}/video/').status_code, 404)

    def test_category_counts_preserve_workflow_order_and_admin_sorting(self):
        self.category.order = 1
        self.category.save(update_fields=['order'])
        categories = self.client.get('/api/tutorials/').json()['categories']
        names = [item['name'] for item in categories]
        self.assertEqual([name for name in names if name != self.category.name], [
            '快速入门', '文献检索', '文献初筛', '文献复筛', '质量评价',
            '数据提取', 'Meta 分析', '账户与购买',
        ])
        self.assertEqual(names.index(self.category.name), 2)
        self.assertEqual(next(item['count'] for item in categories
                              if item['id'] == self.category.pk), 1)

    def test_draft_preview_and_admin_permissions(self):
        url = f'/api/tutorials/{self.draft.pk}/'
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get('/admin/core/tutorial/').status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(f'{url}video/').status_code, 200)
        self.assertEqual(self.client.get('/admin/core/tutorial/').status_code, 200)

    def test_range_head_missing_file_and_nginx_authorization(self):
        url = f'/api/tutorials/{self.lesson.pk}/video/'
        res = self.client.get(url, HTTP_RANGE='bytes=4-11')
        self.assertEqual(res.status_code, 206)
        self.assertEqual(b''.join(res.streaming_content), mp4()[4:12])
        self.assertEqual(res['Content-Range'], f'bytes 4-11/{len(mp4())}')
        self.assertEqual(res['Content-Type'], 'video/mp4')
        self.assertTrue(res['Content-Disposition'].startswith('inline'))
        res = self.client.head(url, HTTP_RANGE='bytes=-4')
        self.assertEqual(res.status_code, 206)
        self.assertEqual(res['Content-Length'], '4')
        self.assertEqual(self.client.get(url, HTTP_RANGE='bytes=500-').status_code, 416)
        self.assertEqual(self.client.get(url, HTTP_RANGE='bytes=1-2,4-5').status_code, 416)
        self.assertEqual(self.client.get(url, HTTP_RANGE='bytes=-0').status_code, 416)
        with override_settings(TUTORIAL_NGINX_ACCEL=True):
            res = self.client.get(url)
            self.assertEqual(res['X-Accel-Redirect'], '/_tutorial_files/' + self.lesson.video.name)
            self.assertEqual(self.client.get(f'/api/tutorials/{self.draft.pk}/video/').status_code, 404)
        self.lesson.video.storage.delete(self.lesson.video.name)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_upload_validation_and_publish_missing_video(self):
        validate_video(video())
        with self.assertRaises(ValidationError):
            validate_video(video('invalid.mov'))
        with self.assertRaises(ValidationError):
            validate_video(SimpleUploadedFile('bad.mp4', b'<html>not a video</html>'))
        with override_settings(TUTORIAL_MAX_UPLOAD_MB=0):
            with self.assertRaises(ValidationError):
                validate_video(video())
        image = io.BytesIO()
        Image.new('RGB', (8, 8)).save(image, 'PNG')
        validate_cover(SimpleUploadedFile('cover.png', image.getvalue()))
        with self.assertRaises(ValidationError):
            validate_cover(SimpleUploadedFile('cover.png', b'fake'))
        self.lesson.video.storage.delete(self.lesson.video.name)
        with self.assertRaises(ValidationError):
            self.lesson.clean()

    def test_admin_upload_publish_and_replace_preserves_old_file_until_commit(self):
        self.client.force_login(self.admin)
        response = self.client.post('/admin/core/tutorial/add/', {
            'title': '后台上传', 'category': self.category.pk, 'description': '测试',
            'feature': 'SEARCH', 'video': video(), 'order': 1, 'published': 'on', '_save': '保存'})
        self.assertEqual(response.status_code, 302)
        item = Tutorial.objects.get(title='后台上传')
        old = item.video.name
        self.assertTrue(item.published)
        page = self.client.get(f'/admin/core/tutorial/{item.pk}/change/')
        self.assertContains(page, '/api/tutorials/')
        self.assertContains(page, 'core/tutorials/upload.js')
        # No new file selected on edit must retain the saved video.
        form = TutorialForm(data={'title': '改标题', 'category': self.category.pk, 'order': 1,
                                  'feature': 'SEARCH', 'published': True}, instance=item)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        with self.captureOnCommitCallbacks(execute=True):
            item.video = video('replacement.mp4')
            item.save()
            self.assertTrue(Path(self.temp.name, old).exists())
        self.assertFalse(Path(self.temp.name, old).exists())
        new = item.video.name
        with self.captureOnCommitCallbacks(execute=True):
            item.delete()
        self.assertFalse(Path(self.temp.name, new).exists())

    def test_shared_references_and_corrupt_storage_paths_are_protected(self):
        name = self.lesson.video.name
        other = Tutorial.objects.create(title='引用同一文件', category=self.category, video=name)
        with self.captureOnCommitCallbacks(execute=True):
            self.lesson.delete()
        self.assertTrue(Path(self.temp.name, name).exists())
        other.video.name = '../outside.mp4'
        other.published = True
        other.save()
        self.assertEqual(self.client.get(f'/api/tutorials/{other.pk}/video/').status_code, 404)
