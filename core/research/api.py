from functools import wraps
from collections.abc import Mapping

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied
from django.core.paginator import Paginator
from django.utils import timezone
from django.http import StreamingHttpResponse
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from core.services.access_policy import ProjectAccessPolicy
from core.services.file_response import private_response_headers
from core.screening.services.import_errors import ScreeningImportError
from .errors import ResearchError
from .models import LiteratureSearch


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
    result['screening_batch_status'] = row.screening_batch.status if row.screening_batch_id else None
    result['retention_expires_at'] = (row.finished_at + timedelta(days=settings.LITERATURE_SEARCH_RETENTION_DAYS)
        if row.finished_at and not row.screening_batch_id else None)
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
        rows = LiteratureSearch.objects.filter(project=project).select_related('screening_batch').order_by('-pk')
        data = paginate(rows, request, search_payload)
        running = rows.filter(status__in=('pending', 'running')).first()
        data['active_run'] = search_payload(running) if running else None
        return Response(data)
    source, query = request.data.get('source'), request.data.get('query')
    if source not in ('pubmed', 'europe_pmc') or not isinstance(query, str) or not 2 <= len(query.strip()) <= 5000:
        raise ResearchError('请选择 PubMed/Europe PMC，并提供 2–5000 字符的检索式。')
    from .limits import budget
    # Zero means retrieve all within the explicitly disclosed resource budgets.
    preview_mode = request.data.get('preview') is True
    limit = integer(request.data.get('limit', 50 if preview_mode else 0),
                    minimum=1 if preview_mode else 0, maximum=200 if preview_mode else budget()['max_records'])
    preview_id = request.data.get('preview_id')
    provenance = {'purpose': 'preview'} if preview_mode else {}
    strategy_snapshot = {'source': source, 'query': query.strip()}
    strategy_id = request.data.get('strategy_id')
    if strategy_id is not None:
        from .models import SearchStrategy
        strategy = visible(SearchStrategy, request, integer(strategy_id))
        if strategy.project_id != project.pk or source != 'pubmed' or strategy.snapshot.get('query') != query.strip():
            raise ResearchError('检索策略与当前项目、数据库或检索式不匹配。')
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
    validate_exportable(row)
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
        return Response({'versions': [{'id': s.pk, 'snapshot': s.snapshot, 'created_at': s.created_at}
            for s in SearchStrategy.objects.filter(project=project).order_by('-pk')[:30]],
            'filters': FILTERS, 'filter_version': FILTER_VERSION, 'source': SOURCE,
            'pubmed_fields': [{'tag': tag, 'label': label} for tag, label in PUBMED_FIELDS.items()]})
    snapshot = compile_strategy(request.data)
    from .runtime import save_configuration, throttle
    throttle(request.user)
    row = save_configuration(SearchStrategy, project=project, user=request.user, field='snapshot', value=snapshot)
    audit(request, project, 'search_strategy_save', {'version_id': row.pk})
    return Response({'id': row.pk, 'snapshot': snapshot, 'created_at': row.created_at}, status=201)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@boundary
def strategy_action(request, action):
    from .strategy import compile_strategy, mesh_lookup, preview, verify_mesh_candidates
    project = project_for(request)
    from .runtime import throttle
    throttle(request.user)

    if action in ('translate-terms', 'annotate'):
        return submit_ai(request, project, action)
    if action == 'verify-mesh':
        return Response({'items': verify_mesh_candidates(request.data.get('candidates'))})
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
        return Response({'id': row.pk, 'config': row.config, 'created_at': row.created_at}, status=201)
    rows = ResearchPromptVersion.objects.filter(project=project).order_by('-pk')[:20]
    return Response({'defaults': DEFAULTS, 'versions': [
        {'id': row.pk, 'config': row.config, 'created_at': row.created_at} for row in rows]})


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
