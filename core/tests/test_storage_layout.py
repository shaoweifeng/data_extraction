"""Stage 5: portable paths, read-only inventory and safe resumable copies."""
import io
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.db import transaction
from django.test import SimpleTestCase, TestCase, override_settings

from core.models import DataFile, Project, SystemOperationState, Task
from core.storage_layout import storage_root, storage_roots, validate_storage_roots, remove_project_directory
from core.services.storage_inventory import inventory
from core.services.storage_relocation import plan, execute
from core.workflow.runtime.workspace import WorkspaceManager
from core.artifacts.services import cleanup_expired_workspaces
from platform_backend.storage_paths import storage_defaults


class StorageDefaultsTests(SimpleTestCase):
    def test_one_root_ignores_obsolete_leaf_env_and_supports_relative_config(self):
        defaults = storage_defaults('/code', {})
        self.assertEqual(defaults['MEDIA_ROOT'], '/code/data')
        moved = storage_defaults('/code', {'PLATFORM_STORAGE_ROOT': '/volume/data',
            'FULLTEXT_UPLOAD_ROOT': '/ignored', 'MEDIA_ROOT': '/ignored'})
        self.assertEqual(set(moved.values()), {'/volume/data'})
        relative = storage_defaults('/code', {'PLATFORM_STORAGE_ROOT': 'runtime'})
        self.assertEqual(relative['MEDIA_ROOT'], '/code/runtime')


class StorageLayoutFixture(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'source'
        values = storage_defaults(self.root / 'code', {'PLATFORM_STORAGE_ROOT': str(self.source)})
        override = override_settings(BASE_DIR=self.root / 'code', **values,
            STATIC_ROOT=self.root / 'static', WHITENOISE_ROOT='', STATICFILES_DIRS=[],
            PLATFORM_STORAGE_ROOT=str(self.source))
        override.enable()
        self.addCleanup(override.disable)
        self.user = get_user_model().objects.create_user('storage-user')
        self.project = Project.objects.create(name='Storage project', owner=self.user)
        self.file = DataFile.objects.create(project=self.project, filename='paper.bin',
            file=ContentFile(b'original', name='paper.bin'), file_size=8)
        self.manifest = self.root / 'copy-plan.json'
        self.target = self.root / 'target'


class StorageLayoutTests(StorageLayoutFixture):
    def test_inventory_is_read_only_and_reports_missing_and_unreferenced_without_deleting(self):
        root = storage_root('feedback')
        root.mkdir(parents=True, exist_ok=True)
        orphan = root / 'unknown.png'
        orphan.write_bytes(b'keep')
        report = inventory(references=True)
        self.assertEqual(report['domains']['data']['referenced_names'], 1)
        self.assertEqual(report['domains']['data']['unreferenced_count'], 1)
        self.assertTrue(orphan.exists())
        self.file.file.storage.delete(self.file.file.name)
        self.assertEqual(inventory(references=True)['domains']['data']['missing_count'], 1)
        with patch('django.db.backends.utils.CursorWrapper.execute', side_effect=AssertionError('Must not read DB')):
            output = io.StringIO()
            call_command('storage_inventory', json=True, stdout=output)
        self.assertFalse(json.loads(output.getvalue())['database_accessed'])

    def test_storage_backends_follow_runtime_overrides_and_have_no_public_url(self):
        from core.feedback.storage import feedback_storage
        from core.service_contact.storage import service_contact_storage
        for obj, setting in [(feedback_storage, 'PLATFORM_STORAGE_ROOT'), (service_contact_storage, 'PLATFORM_STORAGE_ROOT')]:
            with override_settings(**{setting: str(self.root / 'changed')}):
                self.assertEqual(Path(obj.location), self.root / 'changed')
                with self.assertRaises(ValueError):
                    obj.url('private.png')

    def test_workspace_and_cleanup_follow_a_custom_root_name(self):
        root = self.root / 'tasks-on-volume'
        with override_settings(PLATFORM_STORAGE_ROOT=str(root)):
            task = Task.objects.create(project=self.project, task_type='rescreen_pdf')
            workspace = WorkspaceManager(self.project.pk, 'rescreen_pdf', task.pk).prepare()
            self.assertTrue(workspace.is_relative_to(root))
            manager = WorkspaceManager(self.project.pk, 'rescreen_pdf', task.pk)
            self.assertTrue(manager.create_stop_signal().is_relative_to(root))
            self.assertEqual(cleanup_expired_workspaces(root / 'projects', 10**12, protected_project_ids={self.project.pk}), 0)
            self.assertTrue(workspace.exists())
            self.assertEqual(cleanup_expired_workspaces(root / 'projects', 10**12), 1)

    def test_only_current_project_task_logs_and_checkpoints_are_read(self):
        from core.services.progress_service import read_task_logs
        from core.storage_layout import existing_project_file, task_directory
        old = self.root / 'old-tasks/project_1/run/logs/task.log'
        old.parent.mkdir(parents=True)
        old.write_text('old')
        current = task_directory(self.project.pk, 11) / 'logs/task.log'
        current.parent.mkdir(parents=True)
        current.write_text('current')
        checkpoint = current.parent.parent / 'checkpoints/checkpoint.json'
        checkpoint.parent.mkdir()
        checkpoint.write_text('{}')
        task = Task.objects.create(project=self.project, task_type='ai_screen', log_file=str(current))
        self.assertEqual(read_task_logs(task.pk)['log_content'], 'current')
        self.assertEqual(existing_project_file(str(checkpoint), self.project.pk), checkpoint.resolve())
        self.assertIsNone(existing_project_file(str(old), self.project.pk))
        self.assertIsNone(existing_project_file(str(current), self.project.pk + 1))

    def test_project_directory_cleanup_refuses_symlink_aliases(self):
        root = storage_root('media')
        external = self.root / 'external'
        external.mkdir()
        (external / 'keep').write_text('keep')
        target = root / 'projects' / '987'
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(external, target_is_directory=True)
        self.assertFalse(remove_project_directory('media', 987))
        self.assertTrue((external / 'keep').exists())

    def test_project_delete_is_deferred_and_a_rollback_preserves_files(self):
        file_path = Path(self.file.file.path)
        try:
            with transaction.atomic():
                self.project.delete()
                raise RuntimeError('rollback')
        except RuntimeError:
            pass
        self.assertTrue(file_path.exists())
        project = Project.objects.get(owner=self.user)
        with self.captureOnCommitCallbacks(execute=True):
            project.delete()
            self.assertTrue(file_path.exists())
        self.assertFalse(file_path.exists())

    def test_layout_validation_rejects_overlapping_or_public_roots(self):
        self.assertEqual(validate_storage_roots(), [])
        with override_settings(STATIC_ROOT=str(self.source)):
            self.assertTrue(validate_storage_roots())

    def test_copy_plan_and_verify_are_non_destructive_and_apply_is_idempotent(self):
        data = plan(self.target, self.manifest)
        self.assertEqual(len(data['files']), 1)
        self.assertFalse(self.target.exists())
        with self.assertRaisesMessage(ValueError, 'maintenance'):
            execute(self.manifest, apply=True, writers_stopped=True)
        SystemOperationState.objects.create(mode='maintenance')
        first = execute(self.manifest, apply=True, writers_stopped=True)
        self.assertEqual(first['copied'], 1)
        second = execute(self.manifest, apply=True, writers_stopped=True)
        self.assertEqual(second['copied'], 0)
        self.assertEqual(execute(self.manifest)['verified'], 1)
        copied = Path(data['destinations']['data']) / self.file.file.name
        self.assertEqual(copied.read_bytes(), b'original')
        self.assertEqual(Path(self.file.file.path).read_bytes(), b'original')
        self.assertEqual(copied.stat().st_mode & 0o777, 0o600)
        self.file.refresh_from_db()
        self.assertEqual(self.file.file_size, 8)

    def test_changed_sources_conflicts_and_active_tasks_are_rejected(self):
        data = plan(self.target, self.manifest)
        SystemOperationState.objects.create(mode='maintenance')
        task = Task.objects.create(project=self.project, task_type='rescreen_pdf', status='running')
        with self.assertRaisesMessage(ValueError, 'Active tasks'):
            execute(self.manifest, apply=True, writers_stopped=True)
        task.status = 'completed'
        task.save(update_fields=['status'])
        target = Path(data['destinations']['data']) / self.file.file.name
        target.parent.mkdir(parents=True)
        target.write_bytes(b'conflict')
        with self.assertRaisesMessage(ValueError, 'conflict'):
            execute(self.manifest, apply=True, writers_stopped=True)
        self.assertEqual(target.read_bytes(), b'conflict')
        Path(self.file.file.path).write_bytes(b'CHANGED!')
        with self.assertRaisesMessage(ValueError, 'checksum'):
            execute(self.manifest)

    def test_copy_refuses_missing_inventory_entries_overlap_and_symlink_sources(self):
        with self.assertRaisesMessage(ValueError, 'disjoint'):
            plan(storage_root('media') / 'nested', self.manifest)
        plan(self.target, self.manifest)
        (storage_root('media') / 'new.bin').write_bytes(b'new')
        with self.assertRaisesMessage(ValueError, 'inventory changed'):
            execute(self.manifest)
        self.manifest.unlink()
        link = storage_root('media') / 'alias'
        link.symlink_to(self.root / 'secret')
        with self.assertRaisesMessage(ValueError, 'symlinks'):
            plan(self.target, self.manifest)

    def test_remote_backends_cannot_be_mistaken_for_a_complete_local_copy(self):
        with patch('core.services.storage_inventory.nonlocal_domains', return_value=['qa_fulltext']):
            self.assertIn('qa_fulltext', inventory()['nonlocal_domains'])
            with self.assertRaisesMessage(ValueError, 'Remote storage'):
                plan(self.target, self.manifest)
        self.assertFalse(self.manifest.exists())

    def test_a_writer_changing_an_already_copied_source_cannot_report_success(self):
        import shutil
        original_copy = shutil.copyfileobj
        source = Path(self.file.file.path)
        plan(self.target, self.manifest)
        SystemOperationState.objects.create(mode='maintenance')
        def changing_copy(input_file, output, length):
            original_copy(input_file, output, length)
            source.write_bytes(b'CHANGED!')
        with patch('core.services.storage_relocation.shutil.copyfileobj', side_effect=changing_copy):
            with self.assertRaisesMessage(ValueError, 'changed during copy'):
                execute(self.manifest, apply=True, writers_stopped=True)


class UnifiedStorageContractTests(StorageLayoutFixture):
    def test_all_file_backends_write_one_tree_with_feature_scoped_keys(self):
        from types import SimpleNamespace
        from uuid import uuid4
        from core.storage_backend import PrivateDataStorage
        from core.fulltext.storage import PrivateFulltextStorage, fulltext_upload_path
        from core.quality.storage import PrivateQAStorage, qa_fulltext_upload_path
        from core.screening.storage import PrivateScreeningStorage, screening_import_upload_path
        from core.rescreening.storage import PrivateRescreenStorage, PrivateRescreenExportStorage, rescreen_upload_path, rescreen_export_path
        from core.feedback.models import feedback_attachment_path
        from core.feedback.storage import FeedbackStorage
        from core.external_images.models import external_image_upload_path
        from core.external_images.storage import ExternalImageStorage
        from core.service_contact.storage import ServiceContactStorage
        from core.models import service_contact_qr_upload_path
        from django.utils import timezone
        pid = self.project.pk
        samples = [
            (PrivateScreeningStorage(), screening_import_upload_path(SimpleNamespace(import_batch=SimpleNamespace(project_id=pid), import_batch_id=7), 'source.ris'), f'projects/{pid}/screening/imports/7/'),
            (PrivateRescreenStorage(), rescreen_upload_path(SimpleNamespace(batch=SimpleNamespace(project_id=pid), batch_id=8), 'source.xml'), f'projects/{pid}/rescreening/imports/8/'),
            (PrivateRescreenExportStorage(), rescreen_export_path(SimpleNamespace(project_id=pid), 'results.xlsx'), f'projects/{pid}/rescreening/exports/'),
            (PrivateFulltextStorage(), fulltext_upload_path(SimpleNamespace(project_id=pid, asset_key=uuid4()), 'paper.pdf'), f'projects/{pid}/fulltext/'),
            (PrivateQAStorage(), qa_fulltext_upload_path(SimpleNamespace(qa_reference=SimpleNamespace(project_id=pid), qa_reference_id=9), 'paper.pdf'), f'projects/{pid}/fulltext/qa-9/'),
            (FeedbackStorage(), feedback_attachment_path(SimpleNamespace(feedback=SimpleNamespace(reporter_user_id=self.user.pk), feedback_id=uuid4(), id=uuid4()), 'screen.png'), 'platform/feedback/'),
            (ExternalImageStorage(), external_image_upload_path(SimpleNamespace(created_at=timezone.now(), id=uuid4()), 'screen.png'), 'platform/external_images/'),
            (ServiceContactStorage(), service_contact_qr_upload_path(None, 'qr.png'), 'platform/service_contact/qr/'),
        ]
        for storage, key, prefix in samples:
            with self.subTest(prefix=prefix):
                self.assertTrue(key.startswith(prefix))
                saved = storage.save(key, ContentFile(b'file-body'))
                self.assertEqual(Path(storage.location), self.source)
                self.assertEqual(Path(storage.path(saved)).read_bytes(), b'file-body')
                with self.assertRaises(ValueError):
                    storage.url(saved)
        report = inventory()
        self.assertEqual(set(report['domains']), {'data'})
        self.assertEqual(report['domains']['data']['file_count'], len(samples) + 1)
        self.assertEqual(Path(PrivateDataStorage().location), self.source)
        self.assertFalse((self.root / 'code' / 'media').exists())
        self.assertFalse((self.root / 'code' / 'private_media').exists())
        self.assertFalse((self.root / 'code' / 'workspaces').exists())

    def test_artifact_keys_support_future_features_and_never_use_user_path_components(self):
        from types import SimpleNamespace
        from core.models import data_file_upload_path
        for stage, feature, category in [('SCREEN_1', 'screening', 'exports'),
                ('QUALITY', 'quality', 'charts'), ('EXTRACT', 'extraction', 'exports'),
                ('CUSTOM_MODULE', 'custom_module', 'exports')]:
            obj = SimpleNamespace(project_id=self.project.pk, stage=SimpleNamespace(stage_key=stage), data_category='output')
            first = data_file_upload_path(obj, '../../untrusted.png')
            second = data_file_upload_path(obj, '../../untrusted.png')
            self.assertTrue(first.startswith(f'projects/{self.project.pk}/{feature}/{category}/'))
            self.assertNotIn('..', first)
            self.assertNotEqual(first, second)

    def test_large_request_upload_uses_private_temporary_root_and_closes_cleanly(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import RequestFactory
        with override_settings(FILE_UPLOAD_MAX_MEMORY_SIZE=0):
            request = RequestFactory().post('/', {'file': SimpleUploadedFile('paper.pdf', b'upload-body')})
            upload = request.FILES['file']
            path = Path(upload.temporary_file_path())
            self.assertEqual(path.parent, self.source / 'platform/temporary/uploads')
            self.assertEqual(upload.read(), b'upload-body')
            self.assertTrue(path.exists())
            request.close()
            self.assertFalse(path.exists())

    def test_task_retention_preserves_recent_nested_writes_and_formal_artifacts(self):
        import os
        from core.storage_layout import task_directory
        task = Task.objects.create(project=self.project, task_type='ai_screen', status='completed')
        workspace = WorkspaceManager(self.project.pk, task.task_type, task.pk).prepare()
        task_root = task_directory(self.project.pk, task.pk)
        log = task_root / 'logs' / 'task.log'
        log.parent.mkdir()
        log.write_text('recent write')
        os.utime(task_root, (1, 1))
        projects = self.source / 'projects'
        self.assertEqual(cleanup_expired_workspaces(projects, 2), 0)
        os.utime(log, (1, 1))
        self.assertEqual(cleanup_expired_workspaces(projects, 2), 1)
        self.assertFalse(workspace.exists())
        self.assertTrue(Path(self.file.file.path).exists())

    def test_formal_artifact_removes_only_task_copy_after_commit(self):
        from core.artifacts.services import persist_generated_artifact
        task = Task.objects.create(project=self.project, task_type='export')
        workspace = WorkspaceManager(self.project.pk, 'export', task.pk).prepare()
        path = workspace / 'report.xlsx'
        path.write_bytes(b'final report')
        with self.captureOnCommitCallbacks(execute=True):
            artifact = persist_generated_artifact(project=self.project, stage=None, step=None,
                creator=self.user, file_path=path, filename='report.xlsx', description='report')
            self.assertTrue(path.exists())
        self.assertFalse(path.exists())
        self.assertEqual(Path(artifact.file.path).read_bytes(), b'final report')
        self.assertTrue(artifact.file.name.startswith(f'projects/{self.project.pk}/general/exports/'))

    def test_persisting_a_copy_of_a_log_does_not_delete_the_log(self):
        from core.artifacts.services import persist_generated_artifact
        from core.storage_layout import task_directory
        task = Task.objects.create(project=self.project, task_type='export')
        source = task_directory(self.project.pk, task.pk) / 'logs' / 'original.log'
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(b'keep the audit log')
        with self.captureOnCommitCallbacks(execute=True):
            persist_generated_artifact(project=self.project, stage=None, step=None,
                creator=self.user, file_path=source, filename='log-copy.txt', description='copy')
        self.assertEqual(source.read_bytes(), b'keep the audit log')

    def test_private_backend_refuses_writes_through_project_subtree_symlinks(self):
        from core.fulltext.storage import PrivateFulltextStorage
        outside = self.root / 'outside'
        outside.mkdir()
        alias = self.source / 'projects' / str(self.project.pk) / 'fulltext'
        alias.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            PrivateFulltextStorage().save(f'projects/{self.project.pk}/fulltext/asset/paper.pdf', ContentFile(b'no write'))
        self.assertEqual(list(outside.iterdir()), [])
