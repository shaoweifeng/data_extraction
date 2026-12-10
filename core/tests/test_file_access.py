"""Private file policy, streaming and project isolation without live services."""
import hashlib
import io
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.core.files.base import ContentFile, File
from django.core.files.storage import FileSystemStorage, Storage
from django.http import Http404
from django.test import Client, RequestFactory, SimpleTestCase, override_settings

from core.fulltext.models import FulltextAsset
from core.models import DataFile, QAFulltextAsset, QAReference, Task
from core.rescreening.models import RescreenCorpus, RescreenImportBatch, RescreenImportFile, RescreenExport
from core.services.file_access import FileAccessPolicy
from core.services.file_response import private_file_response, safe_download_name
from core.services.progress_service import read_task_logs, tail_task_logs
from core.tests.test_access_control import AccessFixture


class PrivateFileResponseTests(SimpleTestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.storage = FileSystemStorage(location=self.root / 'files')
        self.body = b'%PDF-0123456789'
        self.name = self.storage.save('papers/study.pdf', ContentFile(self.body))
        self.file = SimpleNamespace(storage=self.storage, name=self.name)
        self.factory = RequestFactory()

    def response(self, method='get', **headers):
        request = getattr(self.factory, method)('/download/', **headers)
        return private_file_response(request, self.file, filename='研究全文.pdf',
            content_type='application/pdf', as_attachment=False, allow_ranges=True,
            sha256=hashlib.sha256(self.body).hexdigest())

    def consume(self, response):
        self.addCleanup(response.close)
        return b''.join(response.streaming_content)

    def test_full_pdf_and_head_share_private_headers_without_a_head_body(self):
        response = self.response()
        self.assertEqual(self.consume(response), self.body)
        self.assertEqual(response['Cache-Control'], 'private, no-store')
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
        self.assertTrue(response['Content-Disposition'].startswith('inline;'))
        head = self.response('head')
        self.assertEqual(head.status_code, 200)
        self.assertEqual(head.content, b'')
        self.assertEqual(head['Content-Length'], str(len(self.body)))
        self.assertEqual(head['ETag'], response['ETag'])

    def test_single_ranges_suffixes_if_range_and_head(self):
        for range_header, expected in [('bytes=0-4', self.body[:5]), ('bytes=5-', self.body[5:]),
                                        ('bytes=-4', self.body[-4:]), ('bytes=0-999', self.body)]:
            with self.subTest(range_header=range_header):
                response = self.response(HTTP_RANGE=range_header)
                self.assertEqual(response.status_code, 206)
                self.assertEqual(self.consume(response), expected)
                self.assertEqual(int(response['Content-Length']), len(expected))
        response = self.response(HTTP_RANGE='bytes=0-4', HTTP_IF_RANGE='"stale"')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.consume(response), self.body)
        digest = hashlib.sha256(self.body).hexdigest()
        response = self.response(HTTP_RANGE='bytes=0-4', HTTP_IF_RANGE=f'"{digest}"')
        self.assertEqual(response.status_code, 206)
        self.assertEqual(self.consume(response), self.body[:5])
        response = self.response('head', HTTP_RANGE='bytes=0-4')
        self.assertEqual(response.status_code, 206)
        self.assertEqual(response.content, b'')
        self.assertEqual(response['Content-Range'], f'bytes 0-4/{len(self.body)}')

    def test_invalid_and_multiple_ranges_fail_with_416(self):
        for value in ['bytes=0-1,4-5', 'bytes=99-', 'bytes=-0', 'bytes=8-2', 'bytes=-',
                      'bytes=' + '9' * 5000 + '-', 'garbage']:
            with self.subTest(value=value[:40]):
                response = self.response(HTTP_RANGE=value)
                self.assertEqual(response.status_code, 416)
                self.assertEqual(response['Content-Range'], f'bytes */{len(self.body)}')
                self.assertEqual(response['Cache-Control'], 'private, no-store')
        self.storage.delete(self.name)
        self.storage.save(self.name, ContentFile(b''))
        self.assertEqual(self.response(HTTP_RANGE='bytes=0-').status_code, 416)

    def test_missing_unsafe_and_symlink_escape_files_are_never_opened(self):
        for name in ['', '../secret', '/etc/passwd', 'a/../../secret', 'C:/secret',
                     'C:\\secret', 'folder/./secret', 'bad\x00name', 'missing.pdf']:
            with self.subTest(name=name):
                with self.assertRaises(Http404):
                    private_file_response(self.factory.get('/download/'),
                        SimpleNamespace(storage=self.storage, name=name))
        secret = self.root / 'outside.txt'
        secret.write_text('not in storage')
        link = Path(self.storage.location) / 'link.txt'
        link.symlink_to(secret)
        with self.assertRaises(Http404):
            private_file_response(self.factory.get('/download/'),
                SimpleNamespace(storage=self.storage, name='link.txt'))

    def test_filenames_are_safe_and_active_content_cannot_be_previewed_inline(self):
        self.assertEqual(safe_download_name('../../evil\r\n.html'), 'evil.html')
        self.assertEqual(safe_download_name('C:\\upload\\paper.pdf'), 'paper.pdf')
        self.assertEqual(safe_download_name('..'), 'download')
        response = private_file_response(self.factory.get('/download/'), self.file,
            filename='../../evil\r\n.html', as_attachment=False, content_type='text/html')
        self.assertEqual(response['Content-Type'], 'application/octet-stream')
        self.assertEqual(response['Content-Disposition'], 'attachment; filename="evil.html"')
        self.assertEqual(response['Content-Security-Policy'], "default-src 'none'; sandbox")
        response.close()

    def test_closed_response_closes_range_stream_even_before_iteration(self):
        handle = File(io.BytesIO(self.body))
        with patch.object(self.storage, 'open', return_value=handle):
            response = self.response(HTTP_RANGE='bytes=0-4')
            response.close()
            self.assertTrue(handle.closed)
        with patch.object(self.storage, 'open', return_value=File(io.BytesIO(self.body))) as opened:
            response = self.response('head')
            self.assertTrue(opened.return_value.closed)

    def test_remote_storage_requires_no_local_path(self):
        body = self.body
        class RemoteStorage(Storage):
            def size(self, name):
                return len(body)
            def _open(self, name, mode='rb'):
                return File(io.BytesIO(body), name=name)
        response = private_file_response(self.factory.get('/download/', HTTP_RANGE='bytes=0-4'),
            SimpleNamespace(storage=RemoteStorage(), name='papers/study.pdf'),
            allow_ranges=True, content_type='application/pdf', as_attachment=False)
        self.assertEqual(response.status_code, 206)
        self.assertEqual(self.consume(response), body[:5])


class FileEndpointFixture(AccessFixture):
    def setUp(self):
        super().setUp()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        override = override_settings(BASE_DIR=self.root, MEDIA_ROOT=self.root / 'media')
        override.enable()
        self.addCleanup(override.disable)
        self.body = b'%PDF-private-project-file'
        self.datafile = DataFile.objects.create(project=self.project, filename='input.bin',
            file=ContentFile(self.body, name='input.bin'))
        self.asset = FulltextAsset.objects.create(project=self.project, original_filename='paper.pdf',
            raw_file=ContentFile(self.body, name='paper.pdf'), status='ready',
            sha256=hashlib.sha256(self.body).hexdigest(), size_bytes=len(self.body))
        reference = QAReference.objects.create(project=self.project, title='Private QA')
        self.qa_asset = QAFulltextAsset.objects.create(project=self.project, qa_reference=reference,
            raw_file=ContentFile(self.body, name='legacy.pdf'), original_filename='legacy.pdf',
            size_bytes=len(self.body), sha256=hashlib.sha256(self.body).hexdigest())
        corpus = RescreenCorpus.objects.create(project=self.project)
        batch = RescreenImportBatch.objects.create(project=self.project, corpus=corpus,
            source_type='bibliography', base_revision=0, target_revision=1,
            idempotency_key='access', request_hash='hash')
        source = RescreenImportFile.objects.create(batch=batch, raw_file=ContentFile(b'RIS', name='source.ris'),
            original_filename='source.ris', size_bytes=3, sha256='a'*64, source_format='ris')
        self.export = RescreenExport.objects.create(project=self.project, status='completed', format='xlsx',
            idempotency_key='export', request_hash='hash', fingerprint='fingerprint', source_revision=1,
            download_name='results.xlsx', output=ContentFile(b'XLSX', name='results.xlsx'))
        self.urls = [f'/api/files/{self.datafile.pk}/download/',
            f'/api/fulltext/assets/{self.asset.pk}/download/',
            f'/api/qa/fulltext-assets/{self.qa_asset.pk}/download/',
            f'/api/rescreening/imports/files/{source.pk}/download/',
            f'/api/rescreening/exports/{self.export.pk}/download/']


class FileEndpointAccessTests(FileEndpointFixture):
    def test_all_existing_download_endpoints_keep_the_same_project_boundary(self):
        for user in [None, self.other, self.researcher, self.owner, self.admin]:
            client = self.login(user) if user else Client()
            for url in self.urls:
                with self.subTest(user=getattr(user, 'username', 'anonymous'), url=url):
                    response = client.get(url)
                    expected = 401 if user is None else 200 if user in (self.owner, self.admin) else 404
                    self.assertEqual(response.status_code, expected)
                    if expected == 200:
                        self.assertEqual(response['Cache-Control'], 'private, no-store')
                        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
                    response.close()

    def test_head_is_authorized_without_streaming_any_body(self):
        for url in self.urls:
            with self.subTest(url=url):
                response = self.login(self.owner).head(url)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(b''.join(response.streaming_content) if response.streaming else response.content, b'')
                response.close()
                self.assertEqual(self.login(self.other).head(url).status_code, 404)

    def test_missing_physical_files_preserve_feature_error_contracts(self):
        for row, field in [(self.datafile, 'file'), (self.asset, 'raw_file'), (self.qa_asset, 'raw_file'), (self.export, 'output')]:
            stored = getattr(row, field)
            stored.storage.delete(stored.name)
        for index, expected in [(0, 404), (1, 404), (2, 404), (4, 410)]:
            response = self.login(self.owner).get(self.urls[index])
            self.assertEqual(response.status_code, expected)
            self.assertNotIn(str(self.root), response.content.decode())

    def test_mismatched_qa_project_and_anonymous_personal_attachment_fail_closed(self):
        QAFulltextAsset.objects.filter(pk=self.qa_asset.pk).update(project=self.other_project)
        self.assertEqual(self.login(self.owner).get(self.urls[2]).status_code, 404)
        self.assertFalse(FileAccessPolicy.can_read_personal_attachment(AnonymousUser(), self.owner.pk))
        self.assertFalse(FileAccessPolicy.can_read_personal_attachment(self.researcher, self.owner.pk))
        self.assertTrue(FileAccessPolicy.can_read_personal_attachment(self.owner, self.owner.pk))
        self.assertTrue(FileAccessPolicy.can_read_personal_attachment(self.admin, None))

    def test_task_log_paths_cannot_escape_the_owning_project(self):
        good = self.root / 'media' / 'projects' / str(self.project.pk) / 'tasks' / '11' / 'logs' / 'task.log'
        good.parent.mkdir(parents=True)
        good.write_text('own task log\n', encoding='utf-8')
        task = Task.objects.create(project=self.project, task_type='rescreen_ai', log_file=str(good), logs='safe fallback')
        self.assertEqual(read_task_logs(task.pk)['log_content'], 'own task log\n')
        self.assertEqual(tail_task_logs(task.pk), ['own task log'])
        legacy = Path(self.datafile.file.storage.location) / f'projects/{self.project.pk}/tasks/12/logs/task.log'
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text('legacy log\n')
        task.log_file = str(legacy.relative_to(self.root / 'media'))
        task.save(update_fields=['log_file'])
        self.assertEqual(read_task_logs(task.pk)['log_content'], 'legacy log\n')
        foreign = self.root / 'media' / 'projects' / str(self.other_project.pk) / 'tasks' / 'private.log'
        foreign.parent.mkdir(parents=True)
        foreign.write_text('foreign secret')
        link = good.parent / 'link.log'
        link.symlink_to(foreign)
        for value in (str(foreign), str(link), '../workspaces/' + f'project_{self.other_project.pk}/private.log'):
            task.log_file = value
            task.save(update_fields=['log_file'])
            self.assertEqual(read_task_logs(task.pk)['log_content'], 'safe fallback')
            self.assertEqual(tail_task_logs(task.pk), [])
        url = f'/api/tasks/{task.pk}/logs/'
        response = self.login(self.owner).get(url)
        self.assertEqual(response.json()['log_content'], 'safe fallback')
        self.assertEqual(response['Cache-Control'], 'private, no-store')
        self.assertEqual(self.login(self.other).get(url).status_code, 404)

    def test_shared_root_rejects_a_corrupt_cross_project_file_key(self):
        foreign = DataFile.objects.create(project=self.other_project, filename='foreign.bin',
            file=ContentFile(b'foreign secret', name='foreign.bin'))
        DataFile.objects.filter(pk=self.datafile.pk).update(file=foreign.file.name)
        response = self.login(self.owner).get(f'/api/files/{self.datafile.pk}/download/')
        self.assertEqual(response.status_code, 404)
        FulltextAsset.objects.filter(pk=self.asset.pk).update(raw_file=foreign.file.name)
        response = self.login(self.owner).get(self.urls[1])
        self.assertEqual(response.status_code, 404)

    def test_shared_root_rejects_a_symlink_to_another_project(self):
        foreign = DataFile.objects.create(project=self.other_project, filename='foreign.bin',
            file=ContentFile(b'foreign secret', name='foreign.bin'))
        local = Path(self.datafile.file.path)
        local.unlink()
        local.symlink_to(Path(foreign.file.path))
        response = self.login(self.owner).get(f'/api/files/{self.datafile.pk}/download/')
        self.assertEqual(response.status_code, 404)
