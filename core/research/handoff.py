"""Bibliography handoff with stable links to retained search source records."""
import tempfile
import logging
from contextlib import ExitStack

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import UploadedFile
from django.db import transaction

from core.models import Project
from core.screening.models import ReferenceImportBatch, ScreeningCorpus
from core.screening.parsers.validation import validate_reference_record, ReferenceRecordValidationError
from core.screening.services.import_errors import ScreeningImportError
from core.screening.services.import_limits import ImportLimits, validate_projected_reference_count
from core.screening.services.import_service import create_add_import
from .errors import ResearchError
from .exports import write_transfer_parts, records_for_run
from .models import LiteratureSearch


def validate_exportable(run, *, download=False):
    if run.status == 'expired':
        raise ResearchError('检索结果已到保留期限，请重新执行检索。', code='search_results_expired', status=410)
    if run.provenance.get('purpose') == 'preview':
        raise ResearchError('预览不能下载或转入初筛，请先全量获取。')
    allowed = ('completed', 'partial', 'cancelled') if download else ('completed', 'partial')
    if run.status not in allowed or not run.retrieved:
        raise ResearchError('检索尚未完成或没有可导出的记录。')


def handoff_to_screening(run, user, *, acknowledge_partial=False):
    saved_files = []
    try:
        with transaction.atomic():
            # Use the same lock order as uploads: user -> project -> search run.
            get_user_model().objects.select_for_update().get(pk=user.pk)
            Project.objects.select_for_update().get(pk=run.project_id)
            run = LiteratureSearch.objects.select_for_update().select_related('project', 'screening_batch').get(pk=run.pk)
            if run.screening_batch_id:
                from core.screening.services.import_state import batch_source_state
                state = batch_source_state(run.screening_batch)['state']
                if state == 'partial':
                    raise ResearchError('部分导入来源已删除，请先在初筛删除该批次剩余来源，再重新转入，避免重复文献。', code='screening_import_partially_removed', status=409)
                if state != 'removed':
                    return run.screening_batch, False
            validate_exportable(run)
            if run.status == 'partial' and not acknowledge_partial:
                raise ResearchError('当前仅获取部分结果，请明确确认后再转入初筛。', code='partial_acknowledgement_required')
            count = run.records.count()
            if count != run.retrieved:
                raise ResearchError('检索记录数量与任务统计不一致，请核对后重试。', code='search_record_count_mismatch', status=409)
            limits = ImportLimits.from_settings()
            corpus = ScreeningCorpus.objects.filter(project=run.project).first()
            validate_projected_reference_count(corpus.active_reference_count if corpus else 0, count, limits)

            def validate(record):
                try:
                    validate_reference_record(record, limits)
                except ReferenceRecordValidationError as exc:
                    raise ScreeningImportError(exc.code, f"检索记录 {record['source_identifier']}：{exc.message}",
                                               http_status=422) from exc

            from core.storage_layout import scratch_directory
            folder = scratch_directory(run.project_id, 'search')
            with ExitStack() as stack:
                def open_stream():
                    return stack.enter_context(tempfile.SpooledTemporaryFile(
                        max_size=2 * 1024 * 1024, mode='w+b', dir=folder))

                streams = write_transfer_parts(records_for_run(run), open_stream=open_stream,
                    validate=validate, max_file_bytes=limits.max_file_bytes,
                    max_total_bytes=limits.max_total_bytes, max_files=limits.max_files)
                uploads = []
                for index, stream in enumerate(streams, 1):
                    size = stream.tell()
                    stream.seek(0)
                    uploads.append(UploadedFile(file=stream,
                        name=f'search-{run.pk}-{run.source}-part-{index}.xml',
                        content_type='application/xml', size=size))
                batch = create_add_import(project=run.project, user=user, uploaded_files=uploads)
            saved_files = [(f.raw_file.storage, f.raw_file.name) for f in batch.files.all()]
            run.screening_batch = batch
            run.provenance = {**run.provenance, 'screening_batch_id': batch.pk,
                              'handoff_record_count': count, 'handoff_format': 'literature-search-bibliography-v1'}
            run.save(update_fields=['screening_batch', 'provenance'])
            for source in batch.files.select_related('source_file'):
                data_file = source.source_file
                data_file.metadata = {**data_file.metadata, 'literature_search_id': run.pk,
                                      'search_source': run.source, 'search_query': run.query}
                data_file.save(update_fields=['metadata', 'updated_at'])
    except Exception:
        # create_add_import cleans its own failures; this covers later outer-transaction failure.
        for storage, name in saved_files:
            try:
                storage.delete(name)
            except Exception:
                logging.getLogger(__name__).exception('清理检索导入回滚文件失败: %s', name)
        raise
    batch.refresh_from_db()
    return batch, True


def source_records_for_reference(reference):
    """Join by immutable import batch and source key, never by DOI/title guesses."""
    from .models import LiteratureRecord
    origin = reference.import_file.source_file.metadata.get('literature_search_id')
    rows = LiteratureRecord.objects.filter(search__project_id=reference.project_id, identifier=reference.source_record_key)
    return rows.filter(search_id=origin) if origin else rows.filter(search__screening_batch_id=reference.import_batch_id)


def source_records_for_group(group):
    """Dedup keeps source references; retain every database's provenance for a group."""
    from django.db.models import Exists, OuterRef, Q
    from core.screening.models import ReferenceDuplicateMember
    from .models import LiteratureRecord
    members = ReferenceDuplicateMember.objects.filter(group=group,
        reference__project_id=OuterRef('search__project_id'),
        reference__source_record_key=OuterRef('identifier')).filter(
            Q(reference__import_batch_id=OuterRef('search__screening_batch_id')) |
            Q(reference__import_file__source_file__metadata__literature_search_id=OuterRef('search_id')))
    return LiteratureRecord.objects.filter(search__project_id=group.dedup_run.project_id).annotate(
        is_source=Exists(members)).filter(is_source=True)
