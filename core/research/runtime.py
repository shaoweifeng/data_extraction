"""Database admission, progress fencing, storage budgets and recoverable platform tasks."""
import json
import uuid
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from core.models import Project, Task
from core.services.storage_quota_service import enforce_user_storage_quota, StorageQuotaExceeded
from core.workflow.services.lifecycle import transition_task, InvalidStateTransition
from .errors import ResearchError
from .limits import budget
from .models import LiteratureSearch, LiteratureRecord, SearchResourceLock


def resource_lock(key):
    SearchResourceLock.objects.get_or_create(key=key)
    return SearchResourceLock.objects.select_for_update().get(key=key)


@transaction.atomic
def throttle(user, bucket='helpers', maximum=30):
    lock = resource_lock(f'{bucket}:{user.pk}')
    window = int(timezone.now().timestamp())//60
    if lock.window != window:
        lock.window, lock.count = window, 0
    if lock.count >= maximum:
        raise ResearchError('操作过于频繁，请稍后重试。', code='search_rate_limited', status=429)
    lock.count += 1
    lock.save(update_fields=['count', 'window'])


def finish_task(task, status, message=''):
    if not task:
        return
    task.refresh_from_db()
    try:
        if task.status in ('pending', 'queuing') and status == 'completed':
            transition_task(task, 'running', updates={'started_at': timezone.now()})
        if status == 'stopped' and task.status in ('pending', 'queuing', 'running'):
            transition_task(task, 'stopping')
        transition_task(task, status, updates={'completed_at': timezone.now(), 'error_message': message,
            **({'progress': 1.0} if status == 'completed' else {})})
    except InvalidStateTransition:
        # Never overwrite a user cancellation, a recovery, or another terminal generation.
        pass


def report_recovery(task, message):
    """Append recovery outcomes to the same public task log without a new execution."""
    from core.storage_layout import project_path_candidates
    from core.workflow.runtime import TaskReporter
    paths = project_path_candidates(task.log_file, task.project_id) if task and task.log_file else []
    if paths:
        try:
            reporter = TaskReporter(task.pk, str(paths[0].parent.parent))
            try:
                reporter.info(f'[恢复] {message}')
            finally:
                reporter.close()
        except OSError:
            import logging
            logging.getLogger(__name__).exception('恢复日志暂不可写 task=%s', task.pk)


@transaction.atomic
def create_search(*, project, user, source, query, limit, provenance, strategy_snapshot):
    resource_lock('admission')
    resource_lock('storage')
    get_user_model().objects.select_for_update().get(pk=user.pk)
    owner = get_user_model().objects.select_for_update().get(pk=project.owner_id)
    Project.objects.select_for_update().get(pk=project.pk)
    limits = budget()
    from core.screening.models import ScreeningCorpus
    existing_count = ScreeningCorpus.objects.filter(project=project).values_list('active_reference_count', flat=True).first() or 0
    if provenance.get('purpose') != 'preview':
        limits['max_records'] = min(limits['max_records'], max(0, settings_max_references()-existing_count))
        if not limits['max_records']:
            raise ResearchError('初筛文献容量已满，请先清理来源或使用新项目。', code='screening_capacity_full', status=409)
    active = LiteratureSearch.objects.filter(status__in=('pending', 'running'))
    if active.filter(project=project).exists():
        raise ResearchError('当前项目已有检索任务运行。', status=409)
    if active.count() >= limits['global_pending'] or active.filter(created_by=user).count() >= limits['user_pending']:
        raise ResearchError('检索队列已满，请等待已有任务完成。', code='search_queue_full', status=429)
    if limit > limits['max_records']:
        raise ResearchError(f"本次最多获取 {limits['max_records']} 条，请缩小范围。", status=400)
    baseline = record_size({'source': source, 'query': query, 'strategy_snapshot': strategy_snapshot,
                            'provenance': provenance, 'limits_snapshot': limits,
                            'task_config': {'source': source, 'query': query, 'limits': limits}}) + 1024
    stored = global_storage()
    if stored + baseline > limits['global_storage_bytes']:
        raise ResearchError('检索存储预算已满，请稍后重试或清理无用项目。', code='search_storage_limit', status=413)
    try:
        enforce_user_storage_quota(owner, baseline)
    except StorageQuotaExceeded as exc:
        raise ResearchError(str(exc), code=exc.code, status=413) from exc
    if LiteratureSearch.objects.filter(created_by=user, created_at__gte=timezone.now()-timedelta(minutes=1)).count() >= 6:
        raise ResearchError('检索请求过于频繁，请稍后重试。', status=429)
    from core.workflow.services import task_launcher
    task = task_launcher.create_step_task(project.pk, 'literature_search', user.pk,
        {'source': source, 'query': query, 'limits': limits})
    run = LiteratureSearch.objects.create(project=project, created_by=user, source=source, query=query,
        limit=limit, provenance=provenance, strategy_snapshot=strategy_snapshot,
        task=task, limits_snapshot=limits, storage_bytes=baseline)
    adjust_storage(baseline)
    task.config = {**task.config, 'literature_search_id': run.pk}
    task.save(update_fields=['config'])
    from core.services.task_service import log_task_start
    log_task_start(project.pk, task.task_type, task.pk, user)
    return run


@transaction.atomic
def claim_search(run_id):
    resource_lock('admission')
    run = LiteratureSearch.objects.select_for_update().select_related('task').get(pk=run_id)
    limits = run.limits_snapshot or budget()
    if run.status != 'pending':
        return run, False
    if run.task_id and run.task.status in ('stopping', 'stopped', 'failed'):
        run.status, run.error, run.finished_at = 'cancelled', '平台任务已停止。', timezone.now()
        run.save(update_fields=['status', 'error', 'finished_at'])
        return run, False
    if (timezone.now()-run.created_at).total_seconds() > limits['queue_seconds']:
        run.status, run.error, run.finished_at = 'failed', '排队超过期限，请重试检索。', timezone.now()
        run.save(update_fields=['status', 'error', 'finished_at'])
        finish_task(run.task, 'failed', run.error)
        return run, False
    if LiteratureSearch.objects.filter(status='running').count() >= min(limits['global_running'], budget()['global_running']):
        if run.task and run.task.status == 'pending':
            transition_task(run.task, 'queuing')
        return run, None
    run.status, run.started_at, run.heartbeat_at = 'running', timezone.now(), timezone.now()
    run.execution_token = uuid.uuid4().hex
    run.save(update_fields=['status', 'started_at', 'heartbeat_at', 'execution_token'])
    if run.task:
        transition_task(run.task, 'running', updates={'started_at': timezone.now()})
    return run, True


def check_live(run):
    limits = run.limits_snapshot or budget()
    if run.started_at and (timezone.now()-run.started_at).total_seconds() > limits['run_seconds']:
        raise ResearchError('检索达到总执行期限，已保存的部分可查看或重试。', code='search_timeout')
    current = LiteratureSearch.objects.filter(pk=run.pk, status='running')
    if run.execution_token:
        current = current.filter(execution_token=run.execution_token)
    if not current.exists() or (run.task_id and Task.objects.filter(pk=run.task_id,
            status__in=('stopping', 'stopped', 'failed')).exists()):
        raise ResearchError('检索已停止，已获取记录保留。', code='cancelled')
    current.update(heartbeat_at=timezone.now())


def record_size(row):
    return len(json.dumps(row, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))


def global_storage():
    return resource_lock('storage').used_bytes


def adjust_storage(delta):
    lock = resource_lock('storage')
    lock.used_bytes = max(0, lock.used_bytes+delta)
    lock.save(update_fields=['used_bytes'])


@transaction.atomic
def reconcile_storage():
    lock = resource_lock('storage')
    from .models import ResearchAICall, SearchStrategy, ResearchPromptVersion
    lock.used_bytes = sum(model.objects.aggregate(n=Sum('storage_bytes'))['n'] or 0
                         for model in (LiteratureSearch, ResearchAICall, SearchStrategy, ResearchPromptVersion))
    lock.save(update_fields=['used_bytes'])
    return lock.used_bytes


@transaction.atomic
def save_configuration(model, *, project, user, field, value):
    resource_lock('storage')
    owner = get_user_model().objects.select_for_update().get(pk=project.owner_id)
    incoming = record_size(value)+512
    if incoming > 256*1024 or global_storage()+incoming > budget()['global_storage_bytes']:
        raise ResearchError('检索配置或存储预算超过上限。', code='search_storage_limit', status=413)
    try:
        enforce_user_storage_quota(owner, incoming)
    except StorageQuotaExceeded as exc:
        raise ResearchError(str(exc), code=exc.code, status=413) from exc
    row = model.objects.create(project=project, created_by=user, storage_bytes=incoming, **{field: value})
    adjust_storage(incoming)
    return row


@transaction.atomic
def persist_page(run, rows):
    resource_lock('storage')
    owner = get_user_model().objects.select_for_update().get(pk=run.project.owner_id)
    current = LiteratureSearch.objects.select_for_update().get(pk=run.pk)
    check_live(run)
    limits = run.limits_snapshot or budget()
    metadata_growth = max(0, record_size(run.provenance)-record_size(current.provenance))
    incoming = sum(record_size(row) for row in rows) + metadata_growth
    total = global_storage()
    if current.storage_bytes + incoming > limits['run_storage_bytes'] or total + incoming > min(limits['global_storage_bytes'], budget()['global_storage_bytes']):
        raise ResearchError('检索题录存储预算已达上限，已获取部分保留，请缩小范围。', code='search_storage_limit')
    try:
        enforce_user_storage_quota(owner, incoming)
    except StorageQuotaExceeded as exc:
        raise ResearchError(str(exc), code=exc.code, status=413) from exc
    LiteratureRecord.objects.bulk_create([LiteratureRecord(search=run, **row) for row in rows], batch_size=100)
    current.storage_bytes += incoming
    current.retrieved += len(rows)
    current.heartbeat_at = timezone.now()
    current.total, current.provenance = run.total, run.provenance
    current.save(update_fields=['storage_bytes', 'retrieved', 'heartbeat_at', 'total', 'provenance'])
    adjust_storage(incoming)
    run.storage_bytes, run.retrieved = current.storage_bytes, current.retrieved
    if run.task_id:
        Task.objects.filter(pk=run.task_id, status='running').update(
            progress=min(.99, run.retrieved/max(1, min(run.total, limits['max_records']))))


@transaction.atomic
def cancel_search(run):
    current = LiteratureSearch.objects.select_for_update().select_related('task').get(pk=run.pk)
    if current.status not in ('pending', 'running'):
        raise ResearchError('该任务已结束。', status=409)
    current.status, current.error, current.finished_at = 'cancelled', '用户已停止获取；已保存记录保留。', timezone.now()
    current.save(update_fields=['status', 'error', 'finished_at'])
    finish_task(current.task, 'stopped', current.error)
    return current


def recover_and_cleanup(*, now=None, task_ids=None):
    now = now or timezone.now()
    recovered = purged = 0
    active = LiteratureSearch.objects.filter(status__in=('pending', 'running'))
    if task_ids is not None:
        active = active.filter(task_id__in=task_ids)
    for run in active.select_related('task'):
        limits = run.limits_snapshot or budget()
        expired = ((run.status == 'pending' and (now-run.created_at).total_seconds() > limits['queue_seconds']) or
                   (run.status == 'running' and (now-(run.heartbeat_at or run.started_at or run.created_at)).total_seconds() > limits['heartbeat_seconds']) or
                   (run.started_at and (now-run.started_at).total_seconds() > limits['run_seconds'] + 30))
        if expired or task_ids is not None:
            with transaction.atomic():
                locked = LiteratureSearch.objects.select_for_update().get(pk=run.pk)
                # Check heartbeat again after waiting for a concurrent page commit.
                if locked.status != run.status or locked.heartbeat_at != run.heartbeat_at:
                    continue
                locked.status = 'partial' if locked.retrieved else 'failed'
                locked.error, locked.finished_at = '执行中断或超过期限，已获取记录保留；重试会新建一轮。', now
                locked.save(update_fields=['status', 'error', 'finished_at'])
                finish_task(run.task, 'failed', locked.error)
                report_recovery(run.task, locked.error)
                recovered += 1
    if task_ids is not None:
        return {'recovered': recovered, 'purged_records': 0}
    from django.conf import settings
    cutoff = now-timedelta(days=settings.LITERATURE_SEARCH_RETENTION_DAYS)
    candidates = LiteratureSearch.objects.filter(screening_batch__isnull=True,
        finished_at__lt=cutoff).exclude(status__in=('pending', 'running', 'expired'))
    for run_id in candidates.values_list('pk', flat=True)[:1000].iterator():
        with transaction.atomic():
            resource_lock('storage')
            run = LiteratureSearch.objects.select_for_update().get(pk=run_id)
            if run.screening_batch_id or run.status in ('pending', 'running', 'expired'):
                continue
            purged += run.records.count()
            run.records.all().delete()
            old_size = run.storage_bytes
            run.storage_bytes, run.status = record_size({'query': run.query, 'source': run.source})+512, 'expired'
            run.strategy_snapshot, run.provenance = {}, {'expired': True}
            run.error = '未转入初筛的检索结果已到保留期限，可重新检索。'
            run.save(update_fields=['storage_bytes', 'status', 'error', 'strategy_snapshot', 'provenance'])
            adjust_storage(run.storage_bytes-old_size)
            if run.task_id:
                Task.objects.filter(pk=run.task_id).update(config={'literature_search_id': run.pk,
                    'source': run.source, 'expired': True})
    return {'recovered': recovered, 'purged_records': purged}


def settings_max_references():
    from django.conf import settings
    return settings.SCREENING_IMPORT_MAX_REFERENCES


def stop_platform_task(task):
    if task.task_type == 'literature_search':
        run = LiteratureSearch.objects.filter(task=task).first()
        if not run:
            return False
        cancel_search(run)
        return True
    if task.task_type == 'search_ai':
        with transaction.atomic():
            locked = Task.objects.select_for_update().get(pk=task.pk)
            if locked.status not in ('pending', 'queuing', 'running'):
                return False
            was_queued = locked.status in ('pending', 'queuing')
            # Keep an in-flight provider's lease until the public executor
            # unwinds. A queued task can be removed under the same claim lock.
            finish_task(locked, 'stopped', '已请求停止 AI 辅助；当前调用返回后统一核对用量。')
            if was_queued:
                from core.services.concurrency_service import cancel_queue
                cancel_queue(task.pk, 1)
        from .models import ResearchAICall
        ResearchAICall.objects.filter(task=task, status='pending').update(status='failed',
            error_code='search_ai_stopped', error_message='AI 辅助已在执行前停止。',
            http_status=409, finished_at=timezone.now())
        return True
    return False
