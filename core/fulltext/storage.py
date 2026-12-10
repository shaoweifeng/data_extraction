from core.storage_backend import PrivateDataStorage
import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateFulltextStorage(PrivateDataStorage):
    pass


def fulltext_upload_path(instance, filename):
    from core.storage_layout import generated_project_key
    return generated_project_key(instance.project_id, 'fulltext', str(instance.asset_key), filename)


@contextmanager
def materialized_storage_path(field_file, *, suffix='', max_bytes=None):
    """Local or remote Storage, with bounded temporary bodies and unconditional cleanup."""
    from core.fulltext.errors import FulltextError
    try:
        path = field_file.path
    except (AttributeError, NotImplementedError):
        path = None
    if path and os.path.exists(path):
        if max_bytes is not None and os.path.getsize(path) > max_bytes:
            raise FulltextError('file_too_large', '私有 PDF 超过允许大小。')
        yield path
        return
    from core.storage_layout import scratch_directory
    instance = field_file.instance
    folder = scratch_directory(instance.project_id, 'fulltext')
    temporary = NamedTemporaryFile(prefix='fulltext-', suffix=suffix, dir=folder, delete=False)
    try:
        field_file.open('rb')
        size = 0
        with temporary:
            while body := field_file.read(1024*1024):
                size += len(body)
                if max_bytes is not None and size > max_bytes:
                    raise FulltextError('file_too_large', '私有 PDF 超过允许大小。')
                temporary.write(body)
        yield temporary.name
    finally:
        temporary.close()
        try:
            field_file.close()
        except Exception:
            pass
        try:
            os.unlink(temporary.name)
        except FileNotFoundError:
            pass
