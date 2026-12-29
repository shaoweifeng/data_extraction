"""Platform-owned tutorial files, outside project quota and retention domains."""
import os
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class TutorialStorage(FileSystemStorage):
    @property
    def base_location(self):
        return settings.TUTORIAL_STORAGE_ROOT

    @property
    def location(self):
        return os.path.abspath(self.base_location)

    def url(self, name):
        # Access is resolved through a published Tutorial, never an arbitrary key.
        raise ValueError('请使用教程预览链接。')


tutorial_storage = TutorialStorage()


def tutorial_upload_path(instance, filename):
    suffix = Path(filename).suffix.lower()
    folder = 'videos' if suffix == '.mp4' else 'covers'
    return f'{folder}/{uuid4().hex}{suffix}'
