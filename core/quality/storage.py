"""Private storage helpers for quality-evaluation full text assets."""
from core.storage_backend import PrivateDataStorage

from pathlib import Path

from django.core.files.storage import storages
from django.utils.deconstruct import deconstructible


def _asset_file(instance, filename):
    from core.storage_layout import generated_project_key
    return generated_project_key(instance.qa_reference.project_id, 'fulltext', f'qa-{instance.qa_reference_id}', filename)


def qa_fulltext_upload_path(instance, filename):
    return _asset_file(instance, Path(filename).name if Path(filename).suffix else 'original.pdf')


def qa_extracted_text_upload_path(instance, filename):
    return _asset_file(instance, 'extracted.txt')


def qa_chunk_index_upload_path(instance, filename):
    return _asset_file(instance, 'chunks.jsonl')


@deconstructible
class PrivateQAStorage(PrivateDataStorage):
    pass


def qa_fulltext_storage():
    """Resolve the configured backend lazily so migrations remain portable."""
    return storages['qa_fulltext']


from core.fulltext.storage import materialized_storage_path  # noqa: F401 compatibility export
