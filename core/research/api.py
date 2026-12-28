from functools import wraps
from django.db.models import Count, OuterRef, Subquery
from collections.abc import Mapping

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied
from django.core.paginator import Paginator
from django.utils import timezone
from django.http import StreamingHttpResponse
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from core.models import Project
from core.services.access_policy import ProjectAccessPolicy
from core.services.file_response import private_response_headers
from core.screening.services.import_errors import ScreeningImportError
from .errors import ResearchError
from .models import LiteratureSearch
from .presentation import searches_for, strategy_versions, full_runs


def boundary(func):
    @wraps(func)
    def wrapped(*args, **kwargs):
        try:
            req = args[0]
            if req.method in ('POST', 'PUT') and not isinstance(req.data, Mapping):
                raise ResearchError('请求正文必须是 JSON 对象。')
            return func(*args, **kwargs)
        except ResearchError as exc:
            return Response({'error': str(exc), 'code': exc.code}, status=exc.status)
        except ScreeningImportError as exc:
            return Response({'error': str(exc), 'code': exc.code}, status=exc.http_status)
        except ObjectDoesNotExist:
            return Response({'error': '资源不存在。'}, status=404)
        except PermissionDenied:
            return Response({'error': '无权访问该项目。'}, status=403)
    return wrapped


def integer(value, minimum=1, maximum=2**31-1):
    try:
        if isinstance(value, (bool, float)):
            raise ValueError
        result = int(value)
    except (ValueError, TypeError, OverflowError):
        raise ResearchError('参数必须是整数。')
    if not minimum <= result <= maximum:
        raise ResearchError(f'参数必须在 {minimum}–{maximum} 之间。')
    return result


def project_for(request):
    data = request.query_params if request.method == 'GET' else request.data
    return ProjectAccessPolicy.require_project(request.user, integer(data.get('project_id')))


def visible(model, request, pk):
    return model.objects.get(pk=pk, project__in=ProjectAccessPolicy.visible_projects(request.user))


def paginate(query, request, serialize):
    page = integer(request.query_params.get('page', 1))
    size = integer(request.query_params.get('page_size', 50), maximum=200)
    pages = Paginator(query, size)
    if page > pages.num_pages:
        raise ResearchError('页码超出范围。')
    return {'items': [serialize(r) for r in pages.page(page)], 'total': pages.count, 'pages': pages.num_pages, 'page': page}


def search_payload(row):
    from datetime import timedelta
    from django.conf import settings
    result = {k: getattr(row, k) for k in ('id', 'source', 'query', 'limit', 'status', 'total', 'retrieved',
        'error', 'provenance', 'strategy_snapshot', 'limits_snapshot', 'screening_batch_id', 'task_id', 'started_at', 'heartbeat_at', 'storage_bytes', 'created_at', 'finished_at')}
    if not hasattr(row, 'display_number'):
        display = searches_for(row.project_id).filter(pk=row.pk).values('display_number', 'topic_name', 'topic_key').first() or {}
        row.display_number, row.topic_name = display.get('display_number', 1), display.get('topic_name', '')
        row.topic_key = display.get('topic_key', '')
    result['topic_id'] = row.topic_key
    result['display_number'], result['topic'] = row.display_number, row.topic_name
    from core.screening.services.import_state import batch_source_state
    availability = batch_source_state(row.screening_batch) if row.screening_batch_id else None
    result['screening_import_state'] = availability['state'] if availability else None
    result['screening_active_count'] = availability['active_reference_count'] if availability else 0
    result['screening_batch_status'] = row.screening_batch.status if row.screening_batch_id else None
    result['retention_expires_at'] = (row.finished_at + timedelta(days=settings.LITERATURE_SEARCH_RETENTION_DAYS)
        if row.finished_at and row.provenance.get('purpose') == 'preview' and not row.screening_batch_id else None)
    return result


def dispatch(row):
    try:
        from core.workflow.services import task_launcher
        task_launcher.dispatch_step_task(row.task)
    except Exception:
        type(row).objects.filter(pk=row.pk, status='pending').update(status='failed', error='任务未能派发，请检查 Redis 和 Celery Worker。', finished_at=timezone.now())
        if row.task_id:
            from .runtime import finish_task
            finish_task(row.task, 'failed', '检索任务派发失败')
        raise ResearchError('后台任务不可用，请启动 Redis 和 Celery Worker。', status=503)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
@boundary
def searches(request):
    project = project_for(request)
    if request.method == 'GET':
        all_rows = searches_for(project).select_related('screening_batch')
        rows = all_rows
        if 'topic_id' in request.query_params:
            rows = rows.filter(topic_key=request.query_params['topic_id'])
        elif 'topic' in request.query_params:
            topic = request.query_params['topic'].strip()
            if len(topic) > 2000:
                raise ResearchError('研究主题不能超过 2000 字。')
            rows = rows.filter(topic_name=topic)
        data = paginate(rows.order_by('-pk'), request, search_payload)
        data['summary'] = {'completed_full': full_runs(rows).filter(status='completed', retrieved__gt=0).exists(),
                           'running': rows.filter(status__in=('pending', 'running')).exists()}
        running = all_rows.filter(status__in=('pending', 'running')).order_by('-pk').first()
        data['active_run'] = search_payload(running) if running else None
        return Response(data)
    source, query = request.data.get('source'), request.data.get('query')
    if source not in ('pubmed', 'europe_pmc') or not isinstance(query, str) or len(query.strip()) < 2:
        raise ResearchError('请选择 PubMed/Europe PMC，并提供至少 2 字符的检索式。')
    from .date_range import normalize_date_range, apply_date_range
    date_range = normalize_date_range(request.data.get('date_range'))
    if date_range and source != 'pubmed':
        raise ResearchError('发表日期筛选目前仅支持 PubMed。')
    input_query = query.strip()
    query = apply_date_range(input_query, date_range)
    from .limits import budget
    # Zero means retrieve all within the explicitly disclosed resource budgets.
    preview_mode = request.data.get('preview') is True
    limit = integer(request.data.get('limit', 50 if preview_mode else 0),
                    minimum=1 if preview_mode else 0, maximum=200 if preview_mode else budget()['max_records'])
    preview_id = request.data.get('preview_id')
    provenance = {'purpose': 'preview'} if preview_mode else {}
    topic = request.data.get('topic', '')
    if not isinstance(topic, str) or len(topic.strip()) > 2000:
        raise ResearchError('研究主题须为不超过 2000 字的文本。')
    strategy_snapshot = {'source': source, 'query': query.strip(), 'topic': topic.strip()}
    if date_range:
        strategy_snapshot.update(date_range=date_range, input_query=input_query)
    topic_id = request.data.get('topic_id')
    if topic_id is not None:
        if not isinstance(topic_id, str) or len(topic_id) > 100:
            raise ResearchError('研究主题标识无效。')
        strategy_snapshot['topic_id'] = topic_id
    strategy_id = request.data.get('strategy_id')
    if strategy_id is not None:
        from .models import SearchStrategy
        strategy = visible(SearchStrategy, request, integer(strategy_id))
        if strategy.project_id != project.pk or source != 'pubmed' or strategy.snapshot.get('query') != query.strip():
            raise ResearchError('检索策略与当前项目、数据库或检索式不匹配。')
        if 'topic' in request.data and topic.strip() != strategy.snapshot.get('topic', '').strip():
            raise ResearchError('研究主题与已保存策略不一致，请重新保存策略。')
        strategy_topic_id = strategy.snapshot.get('topic_id') or f'legacy:{strategy.pk}'
        if topic_id is not None and topic_id != strategy_topic_id:
            raise ResearchError('研究主题与已保存策略不一致。')
        strategy_snapshot['topic_id'] = strategy_topic_id
        strategy_snapshot['topic'] = strategy.snapshot.get('topic', '').strip()
        strategy_snapshot['strategy_id'] = strategy.pk
        strategy_snapshot['snapshot'] = strategy.snapshot
    if preview_id is not None:
        prior = LiteratureSearch.objects.filter(pk=integer(preview_id), project=project, source=source,
            query=query.strip(), status='completed', limit__gt=0).first()
        if preview_mode or limit or not prior or prior.provenance.get('purpose') != 'preview' or not prior.retrieved:
            raise ResearchError('请先对当前数据库和检索式完成题录预览。')
        provenance['preview_id'] = prior.pk
        if strategy_id is not None and prior.strategy_snapshot != strategy_snapshot:
            raise ResearchError('检索策略与预览时的策略不一致，请重新预览。')
        strategy_snapshot = prior.strategy_snapshot or strategy_snapshot
    from .runtime import create_search
    row = create_search(project=project, user=request.user, source=source, query=query.strip(),
        limit=limit, provenance=provenance, strategy_snapshot=strategy_snapshot)
    dispatch(row)
    row.refresh_from_db()
    return Response(search_payload(row), status=202)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@boundary
def search_detail(request, run_id):
    from .metadata import metadata_for_record
    row = visible(LiteratureSearch, request, run_id)
    data = search_payload(row)
    def serialize(record):
        record.search = row
        bibliography, field_status = metadata_for_record(record)
        return {'id': record.pk, 'identifier': record.identifier,
                **{key: bibliography[key] for key in ('title', 'abstract', 'doi', 'pmid', 'authors', 'journal')},
                'year': bibliography['publication_year'], 'bibliography': bibliography, 'field_status': field_status}
    data['records'] = paginate(row.records.order_by('pk'), request, serialize)
    return Response(data)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
@boundary
def search_export(request, run_id):
    from .exports import ris_chunks, nbib_chunks, records_for_run
    from .handoff import handoff_to_screening, validate_exportable
    row = visible(LiteratureSearch, request, run_id)
    if request.method == 'POST':
        batch, created = handoff_to_screening(row, request.user,
            acknowledge_partial=request.data.get('acknowledge_partial') is True)
        failed = batch.status in ('failed', 'cancelled')
        message = (f'初筛导入批次 #{batch.pk} 未完成，请到初筛查看原因并重试该批次。' if failed else
                   '已交给现有初筛导入流程。' if created else '已转入初筛，继续查看已有导入批次。')
        return Response({'batch_id': batch.pk, 'batch_status': batch.status, 'message': message,
                         **({'error': message} if failed else {})}, status=503 if failed else 202 if created else 200)
    validate_exportable(row, download=True)
    export_format = request.query_params.get('export_format', 'ris')
    if export_format not in ('ris', 'nbib'):
        raise ResearchError('导出格式支持 RIS 或 NBIB。')
    if export_format == 'nbib' and row.records.filter(pmid='').exists():
        raise ResearchError('部分题录没有 PMID，无法生成完整 NBIB，请使用 RIS 导出。', code='nbib_requires_pmid', status=422)
    records = records_for_run(row)
    response = StreamingHttpResponse(nbib_chunks(records) if export_format == 'nbib' else ris_chunks(records),
        content_type='text/plain; charset=utf-8' if export_format == 'nbib' else 'application/x-research-info-systems; charset=utf-8')
    return private_response_headers(response, filename=f'search-{row.pk}.{export_format}',
        content_type=response['Content-Type'])


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@boundary
def retry(request, kind, run_id):
    if kind != 'searches':
        raise ResearchError('任务类型不存在。', status=404)
    model = LiteratureSearch
    old = visible(model, request, run_id)
    if old.status not in ('failed', 'partial', 'cancelled', 'expired'):
        raise ResearchError('任务仍在执行，请先停止或等待异常恢复后重试。', status=409)
    from .runtime import create_search
    row = create_search(project=old.project, user=request.user, source=old.source, query=old.query,
        limit=old.limit, strategy_snapshot=old.strategy_snapshot,
        provenance={**{key: old.provenance[key] for key in ('purpose', 'preview_id') if key in old.provenance},
                    'retry_of': old.pk, 'retry_mode': 'new_run'})
    dispatch(row)
    row.refresh_from_db()
    return Response(search_payload(row), status=202)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
@boundary
def strategies(request):
    from .models import SearchStrategy
    from .strategy import compile_strategy, FILTERS, FILTER_VERSION, PUBMED_FIELDS, SOURCE
    project = project_for(request)
    if request.method == 'GET':
        params = request.query_params
        size = integer(params.get('page_size', 30), maximum=50)
        before = integer(params['before'], maximum=2**63-1) if 'before' in params else None
        rows = strategy_versions(project, topics=params.get('view') == 'topics',
            topic_id=params.get('topic_id'), before=before, size=size + 1)
        return Response({'versions': rows[:size], 'next_before': rows[size-1]['id'] if len(rows) > size else None,
            'filters': FILTERS, 'filter_version': FILTER_VERSION, 'source': SOURCE,
            'pubmed_fields': [{'tag': tag, 'label': label} for tag, label in PUBMED_FIELDS.items()]})
    snapshot = compile_strategy(request.data)
    from .runtime import save_configuration, throttle
    throttle(request.user)
    row = save_configuration(SearchStrategy, project=project, user=request.user, field='snapshot', value=snapshot)
    audit(request, project, 'search_strategy_save', {'version_id': row.pk})
    return Response(strategy_versions(project, version_id=row.pk)[0], status=201)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@boundary
def strategy_action(request, action):
    from .strategy import compile_strategy, mesh_lookup, preview, verify_mesh_candidates
    project = project_for(request)
    if action in ('translate-terms', 'annotate'):
        return submit_ai(request, project, action)
    if action == 'suggest-group':
        if not isinstance(request.data.get('concept'), str) or not request.data['concept'].strip():
            raise ResearchError('请先填写本组的概念名称。')
        from .prompts import active_config
        config, revision = active_config(project)
        return submit_ai(request, project, action, prompt_config=config, prompt_revision=revision)
    if action == 'suggest':
        from .prompts import active_config
        config, revision = active_config(project)
        return submit_ai(request, project, action, prompt_config=config, prompt_revision=revision)
    # Only synchronous helpers share a rate bucket. AI uses the platform slot queue.
    from .runtime import throttle
    throttle(request.user)
    if action == 'verify-mesh':
        return Response({'items': verify_mesh_candidates(request.data.get('candidates'))})
    if action == 'mesh':
        return Response({'items': mesh_lookup(request.data.get('label'))})
    snapshot = compile_strategy(request.data)
    if action == 'compile':
        return Response(snapshot)
    if action == 'preview':
        import time
        deadline = time.monotonic()+25
        if request.data.get('final_only') is True:
            return Response({'final': preview(snapshot['query'], deadline=deadline)})
        return Response({'base': preview(snapshot['base_query'], deadline=deadline),
            'final': preview(snapshot['query'], deadline=deadline) if snapshot['study_types'] else None})
    raise ResearchError('未知操作。', status=404)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@boundary
def cancel_search(request, run_id):
    from core.services.task_service import stop_task
    row = visible(LiteratureSearch, request, run_id)
    if not stop_task(row.task, request.user):
        raise ResearchError('该任务已结束。', status=409)
    row.refresh_from_db()
    return Response(search_payload(row))


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
@boundary
def prompt_settings(request):
    if not ProjectAccessPolicy.can_configure_screening_prompt(request.user):
        raise PermissionDenied('仅研究者和管理员可配置或调试提示词。')
    from .models import ResearchPromptVersion
    from .prompts import DEFAULTS, validate_config
    project = project_for(request)
    if request.method == 'POST':
        config = validate_config(request.data.get('config'))
        from .runtime import save_configuration, throttle
        throttle(request.user)
        row = save_configuration(ResearchPromptVersion, project=project, user=request.user, field='config', value=config)
        audit(request, project, 'search_prompt_save', {'version_id': row.pk})
        return Response({'id': row.pk, 'project_number': ResearchPromptVersion.objects.filter(project=project,pk__lte=row.pk).count(), 'config': row.config, 'created_at': row.created_at}, status=201)
    earlier = ResearchPromptVersion.objects.filter(project_id=OuterRef('project_id'),pk__lte=OuterRef('pk')).order_by().values('project_id').annotate(n=Count('pk')).values('n')
    rows = ResearchPromptVersion.objects.filter(project=project).annotate(project_number=Subquery(earlier)).order_by('-pk')[:20]
    return Response({'defaults': DEFAULTS, 'versions': [
        {'id': row.pk, 'project_number': row.project_number, 'config': row.config, 'created_at': row.created_at} for row in rows]})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@boundary
def prompt_debug(request, action):
    if not ProjectAccessPolicy.can_configure_screening_prompt(request.user):
        raise PermissionDenied('仅研究者和管理员可配置或调试提示词。')
    from .prompts import validate_config, render_prompt
    project = project_for(request)
    config = validate_config(request.data.get('config'))
    mode = request.data.get('mode')
    if mode not in ('topic', 'concept'):
        raise ResearchError('请选择主题拆解或单组扩展。')
    concept = request.data.get('concept') if mode == 'concept' else None
    if mode == 'concept' and not isinstance(concept, str):
        raise ResearchError('请填写测试概念。')
    topic = request.data.get('topic', '')
    if action == 'render':
        return Response({'rendered_prompt': render_prompt(topic, concept, config)})
    if action == 'test':
        return submit_ai(request, project, 'prompt-test', prompt_config=config)
    raise ResearchError('未知操作。', status=404)


def submit_ai(request, project, action, **snapshot):
    from .ai import execute_ai
    data = dict(request.data)
    result = execute_ai(user=request.user, project=project, action=action, payload=data,
        request_key=request.headers.get('Idempotency-Key'),
        operation_snapshot={'payload': data, **snapshot})
    return Response(result, status=202 if 'call_id' in result else 200)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@boundary
def ai_call_detail(request, call_id):
    from .models import ResearchAICall
    from .ai import pending_payload
    row = visible(ResearchAICall, request, call_id)
    # Prompt debugging output may contain researcher-only prompt snapshots.
    if row.action == 'prompt-test' and not ProjectAccessPolicy.can_configure_screening_prompt(request.user):
        raise PermissionDenied()
    if row.status in ('pending', 'running', 'settling'):
        return Response(pending_payload(row), status=202)
    if row.status == 'completed':
        return Response(row.result)
    return Response({'error': row.error_message or 'AI 任务已结束。', 'code': row.error_code or 'search_ai_finished'},
        status=row.http_status if row.http_status >= 400 else 409)


def audit(request, project, operation, detail):
    from core.models import ActivityLog
    ActivityLog.objects.create(project=project, created_by=request.user,
        operation_type=operation, operation_detail=detail)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@boundary
def delete_strategy_topic(request, version_id):
    """Remove a topic from history while preserving downstream source provenance."""
    from django.db import transaction
    from django.db.models import Q
    from django.contrib.auth import get_user_model
    from .models import SearchStrategy
    project = project_for(request)
    with transaction.atomic():
        get_user_model().objects.select_for_update().get(pk=request.user.pk)
        Project.objects.select_for_update().get(pk=project.pk)
        version = SearchStrategy.objects.get(pk=version_id, project=project)
        topic_id = version.snapshot.get('topic_id') or f'legacy:{version.pk}'
        condition = Q(snapshot__topic_id=topic_id)
        if topic_id.startswith('legacy:') and topic_id[7:].isdigit():
            condition |= Q(pk=int(topic_id[7:]), snapshot__topic_id__isnull=True)
        rows = SearchStrategy.objects.select_for_update().filter(project=project).filter(condition)
        count = 0
        for row in rows:
            if not row.snapshot.get('history_deleted'):
                row.snapshot = {**row.snapshot, 'history_deleted': True}
                row.save(update_fields=['snapshot'])
                count += 1
        audit(request, project, 'search_topic_history_delete', {'topic_id': topic_id, 'versions': count})
    return Response({'versions': strategy_versions(project), 'topic_id': topic_id,
                     'message': '已删除历史主题，检索记录及已转入初筛的数据保留。'})
