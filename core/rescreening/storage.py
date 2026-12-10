from pathlib import Path
from uuid import uuid4

from core.storage_backend import PrivateDataStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateRescreenStorage(PrivateDataStorage):
    project_relation = 'batch.project_id'


def rescreen_upload_path(instance, filename):
    from core.storage_layout import project_key
    return f'{project_key(instance.batch.project_id, "rescreening", "imports", str(instance.batch_id))}/{uuid4().hex}{Path(filename).suffix.lower()}'


@deconstructible
class PrivateRescreenExportStorage(PrivateDataStorage):
    pass


def rescreen_export_path(instance, filename):
    from core.storage_layout import generated_project_key
    return generated_project_key(instance.project_id, 'rescreening', 'exports', filename)
