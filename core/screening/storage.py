"""Private filesystem storage for raw screening reference imports."""
from core.storage_backend import PrivateDataStorage

from pathlib import Path
from uuid import uuid4

from django.utils.deconstruct import deconstructible


def screening_import_upload_path(instance, filename):
    """Use server-generated names and keep user filenames out of storage paths."""
    extension = Path(filename).suffix.lower()
    project_id = instance.import_batch.project_id
    from core.storage_layout import project_key
    return f'{project_key(project_id, "screening", "imports", str(instance.import_batch_id))}/{uuid4().hex}{extension}'


@deconstructible
class PrivateScreeningStorage(PrivateDataStorage):
    project_relation = 'import_batch.project_id'
