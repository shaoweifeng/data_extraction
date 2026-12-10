"""Generated-artifact workspace lifecycle tests."""

import os
import tempfile
import time
from pathlib import Path

from django.test import SimpleTestCase, override_settings

from core.artifacts.services import cleanup_expired_workspaces


class WorkspaceCleanupTests(SimpleTestCase):
    def test_cleanup_removes_only_expired_managed_task_directories(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / 'projects'
            project = root / '7' / 'tasks'
            expired = project / '11'
            current = project / '12'
            unmanaged = project / 'keep-me'
            for path in (expired, current, unmanaged):
                path.mkdir(parents=True)
            now = time.time()
            os.utime(expired, (now - 10_000, now - 10_000))
            os.utime(current, (now, now))
            os.utime(unmanaged, (now - 10_000, now - 10_000))

            with override_settings(PLATFORM_STORAGE_ROOT=temp_dir):
                cleaned = cleanup_expired_workspaces(root, now - 100)

            self.assertEqual(cleaned, 1)
            self.assertFalse(expired.exists())
            self.assertTrue(current.exists())
            self.assertTrue(unmanaged.exists())

    def test_cleanup_rejects_a_broad_or_unexpected_root(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaisesRegex(ValueError, 'projects'):
                cleanup_expired_workspaces(Path(temp_dir), time.time())
