import io
import json
import zipfile
from functools import wraps
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Mapping

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.paginator import Paginator
from django.db import transaction
from django.conf import settings
from django.utils import timezone
from django.http import HttpResponse
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from core.fulltext.models import FulltextAsset
from core.services.access_policy import ProjectAccessPolicy
from core.screening.services.import_errors import ScreeningImportError
from .errors import ResearchError
from .models import LiteratureSearch, ExtractedEffect, MetaAnalysisRun
from .extraction import candidates, save_effect, snapshot
from .analysis import prepare_analysis, is_stale
from .tasks import search_task, analysis_task

_local_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='research-local')


def _local_execute(task, pk):
    from django.db import close_old_connections
    close_old_connections()
    try:
        task.run(pk)
    finally:
        close_old_connections()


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
    return {k: getattr(row, k) for k in ('id', 'source', 'query', 'limit', 'status', 'total', 'retrieved',
        'error', 'provenance', 'created_at', 'finished_at')}


def analysis_payload(row, detail=False):
    result = {k: getattr(row, k) for k in ('id', 'status', 'config', 'input_sha256', 'error', 'created_at', 'finished_at')}
    result['stale'] = is_stale(row)
    if detail:
        result.update(result=row.result, input_snapshot=row.input_snapshot)
    return result


def dispatch(task, row):
    try:
        if getattr(settings, 'RESEARCH_LOCAL_EXECUTOR', False):
            _local_pool.submit(_local_execute, task, row.pk)
        else:
            task.delay(row.pk)
    except Exception:
        type(row).objects.filter(pk=row.pk).update(status='failed', error='任务未能派发，请检查本地 Redis 和 Celery Worker。')
        raise ResearchError('后台任务不可用，请启动 Redis 和 Celery Worker。', status=503)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
@boundary
def searches(request):
    project = project_for(request)
    if request.method == 'GET':
        return Response(paginate(LiteratureSearch.objects.filter(project=project).order_by('-pk'), request, search_payload))
    source, query = request.data.get('source'), request.data.get('query')
    if source not in ('pubmed', 'europe_pmc') or not isinstance(query, str) or not 2 <= len(query.strip()) <= 5000:
        raise ResearchError('请选择 PubMed/Europe PMC，并提供 2–5000 字符的检索式。')
    # Zero means retrieve all; a positive value is an explicit sample size.
    preview_mode = request.data.get('preview') is True
    limit = integer(request.data.get('limit', 50 if preview_mode else 0),
                    minimum=1 if preview_mode else 0, maximum=200 if preview_mode else 1000000)
    preview_id = request.data.get('preview_id')
    provenance = {'purpose': 'preview'} if preview_mode else {}
    with transaction.atomic():
        from core.models import Project
        Project.objects.select_for_update().get(pk=project.pk)
        if LiteratureSearch.objects.filter(project=project, status__in=['pending', 'running']).exists():
            raise ResearchError('当前项目已有检索任务运行。', status=409)
        if preview_id is not None:
            prior = LiteratureSearch.objects.filter(pk=integer(preview_id), project=project, source=source,
                query=query.strip(), status='completed', limit__gt=0).first()
            if preview_mode or limit or not prior or prior.provenance.get('purpose') != 'preview' or not prior.retrieved:
                raise ResearchError('请先对当前数据库和检索式完成题录预览。')
            provenance['preview_id'] = prior.pk
        row = LiteratureSearch.objects.create(project=project, created_by=request.user, source=source,
            query=query.strip(), limit=limit, provenance=provenance)
    dispatch(search_task, row)
    row.refresh_from_db()
    return Response(search_payload(row), status=202)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@boundary
def search_detail(request, run_id):
    row = visible(LiteratureSearch, request, run_id)
    data = search_payload(row)
    data['records'] = paginate(row.records.order_by('pk'), request, lambda r: {k: getattr(r, k)
        for k in ('id', 'identifier', 'title', 'abstract', 'doi', 'pmid', 'year', 'authors', 'journal')})
    return Response(data)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
@boundary
def search_export(request, run_id):
    from .search import ris_bytes
    row = visible(LiteratureSearch, request, run_id)
    if row.provenance.get('purpose') == 'preview':
        raise ResearchError('请全量获取后再下载或转入初筛。')
    if row.status not in ('completed', 'partial') or not row.retrieved:
        raise ResearchError('检索尚未完成或没有可导出的记录。')
    if request.method == 'GET' and request.query_params.get('export_format') == 'nbib':
        from django.http import StreamingHttpResponse
        from .search import nbib_chunks
        response = StreamingHttpResponse(nbib_chunks(row.records.order_by('pk')), content_type='text/plain; charset=utf-8')
        response['Content-Disposition'] = f'attachment; filename="search-{row.pk}.nbib"'
        return response
    raw = ris_bytes(row.records.order_by('pk'))
    if request.method == 'POST':
        if row.status == 'partial' and request.data.get('acknowledge_partial') is not True:
            raise ResearchError('当前为部分检索结果，导入前请明确确认。')
        from core.screening.services.import_service import create_add_import
        from core.screening.models import ReferenceImportBatch
        with transaction.atomic():
            row = LiteratureSearch.objects.select_for_update().get(pk=row.pk)
            previous = row.provenance.get('screening_batch_id')
            if previous and ReferenceImportBatch.objects.filter(pk=previous, project=row.project).exists():
                return Response({'batch_id': previous, 'message': '已转入初筛，继续查看已有导入批次。'}, status=200)
            batch = create_add_import(project=row.project, user=request.user,
                uploaded_files=[SimpleUploadedFile(f'search-{row.pk}-{row.source}.ris', raw, content_type='text/plain')])
            row.provenance = {**row.provenance, 'screening_batch_id': batch.pk}
            row.save(update_fields=['provenance'])
        return Response({'batch_id': batch.pk, 'message': '已交给现有初筛导入流程。'}, status=202)
    response = HttpResponse(raw, content_type='application/x-research-info-systems; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="search-{row.pk}.ris"'
    return response


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
@boundary
def effects(request):
    project = project_for(request)
    if request.method == 'GET':
        return Response(paginate(ExtractedEffect.objects.filter(project=project).order_by('pk'), request, snapshot))
    row = save_effect(project, request.user, request.data)
    return Response(snapshot(row), status=201)


@api_view(['GET', 'PUT'])
@permission_classes([IsAuthenticated])
@boundary
def effect_detail(request, effect_id):
    row = visible(ExtractedEffect, request, effect_id)
    if request.method == 'PUT':
        row = save_effect(row.project, request.user, request.data, row_id=row.pk)
    return Response({**snapshot(row), 'history': row.history})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@boundary
def extract_candidates(request):
    project = project_for(request)
    asset = FulltextAsset.objects.get(project=project, pk=integer(request.data.get('asset_id')), status='ready')
    return Response(candidates(asset, integer(request.data.get('page', 1))))


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@boundary
def sources(request):
    project = project_for(request)
    assets = FulltextAsset.objects.filter(project=project, status='ready').order_by('-pk')
    return Response(paginate(assets, request, lambda a: {'id': a.pk, 'filename': a.original_filename,
        'page_count': a.page_count, 'doi': a.primary_doi, 'pmid': a.primary_pmid,
        'download_url': f'/api/fulltext/assets/{a.pk}/download/'}))


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
@boundary
def analyses(request):
    project = project_for(request)
    if request.method == 'GET':
        return Response(paginate(MetaAnalysisRun.objects.filter(project=project).order_by('-pk'), request, analysis_payload))
    with transaction.atomic():
        from core.models import Project
        Project.objects.select_for_update().get(pk=project.pk)
        if MetaAnalysisRun.objects.filter(project=project, status__in=['pending', 'running']).exists():
            raise ResearchError('该项目已有分析正在运行。', status=409)
        row = prepare_analysis(project, request.user, request.data)
    dispatch(analysis_task, row)
    row.refresh_from_db()
    return Response(analysis_payload(row), status=202)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@boundary
def analysis_detail(request, run_id):
    return Response(analysis_payload(visible(MetaAnalysisRun, request, run_id), detail=True))


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@boundary
def analysis_download(request, run_id):
    import base64
    row = visible(MetaAnalysisRun, request, run_id)
    if row.status != 'completed':
        raise ResearchError('分析尚未成功完成。')
    result = {k: v for k, v in row.result.items() if k not in ('forest_png_base64', 'script')}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, data in {'input.json': {'config': row.config, 'rows': row.input_snapshot},
            'result.json': result, 'manifest.json': {'input_sha256': row.input_sha256,
                'script_sha256': row.result['script_sha256'], 'engine': row.result['engine'],
                'stale': is_stale(row)}}.items():
            archive.writestr(name, json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))
        archive.writestr('pairwise.R', row.result['script'])
        archive.writestr('forest.png', base64.b64decode(row.result['forest_png_base64']))
        archive.writestr('README.txt', 'Run: Rscript --vanilla pairwise.R input.json .\n'
            'Use the R/metafor/jsonlite versions in manifest.json.\n'
            'Input-source matching and user confirmation do not independently establish scientific validity.\n')
    response = HttpResponse(buffer.getvalue(), content_type='application/zip')
    response['Content-Disposition'] = f'attachment; filename="meta-analysis-{row.pk}.zip"'
    return response


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@boundary
def retry(request, kind, run_id):
    if kind not in ('searches', 'analyses'):
        raise ResearchError('任务类型不存在。', status=404)
    model, task = (LiteratureSearch, search_task) if kind == 'searches' else (MetaAnalysisRun, analysis_task)
    old = visible(model, request, run_id)
    with transaction.atomic():
        from core.models import Project
        Project.objects.select_for_update().get(pk=old.project_id)
        old.refresh_from_db()
        expired = (timezone.now() - old.created_at).total_seconds() > (90000 if kind == 'searches' else 240)
        if old.status not in ('failed', 'partial', 'cancelled') and not (old.status in ('pending', 'running') and expired):
            raise ResearchError('仅失败、部分完成或超过执行期限的任务可以重试。', status=409)
        if model.objects.filter(project=old.project, status__in=['pending', 'running']).exclude(pk=old.pk).exists():
            raise ResearchError('该项目已有同类任务运行。', status=409)
        if expired:
            model.objects.filter(pk=old.pk).update(status='failed', error='任务已过期，已创建新的重试运行。')
        if kind == 'searches':
            row = LiteratureSearch.objects.create(project=old.project, created_by=request.user,
                source=old.source, query=old.query, limit=old.limit,
                provenance={key: old.provenance[key] for key in ('purpose', 'preview_id') if key in old.provenance})
        else:
            if is_stale(old):
                raise ResearchError('提取数据已变更，请重新选择并确认分析方案。', status=409)
            row = prepare_analysis(old.project, request.user, {**old.config,
                'effect_ids': [r['id'] for r in old.input_snapshot], 'plan_confirmed': True})
    dispatch(task, row)
    row.refresh_from_db()
    return Response(search_payload(row) if kind == 'searches' else analysis_payload(row), status=202)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
@boundary
def effect_csv(request):
    import csv
    from .extraction import CONTEXT_FIELDS
    numeric = ('estimate', 'ci_lower', 'ci_upper', 'events_t', 'total_t', 'events_c', 'total_c',
               'mean_t', 'sd_t', 'n_t', 'mean_c', 'sd_c', 'n_c')
    headers = [*CONTEXT_FIELDS, 'data_kind', *numeric, 'source_document', 'source_location', 'source_quote']
    if request.method == 'GET':
        # No project data is disclosed by the blank template.
        buffer = io.StringIO()
        csv.writer(buffer).writerow(headers)
        response = HttpResponse('\ufeff' + buffer.getvalue(), content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="extraction-template.csv"'
        return response
    project = project_for(request)
    upload = request.FILES.get('file')
    if not upload or not 0 < upload.size <= 1_000_000:
        raise ResearchError('请上传 1 MB 以内的 UTF-8 CSV。')
    try:
        text = upload.read(1_000_001).decode('utf-8-sig')
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames or not set(CONTEXT_FIELDS).issubset(reader.fieldnames):
            raise ResearchError('CSV 表头缺少必要字段，请先下载模板。')
        rows = []
        with transaction.atomic():
            for index, item in enumerate(reader, start=2):
                if index > 201:
                    raise ResearchError('每次最多导入 200 条提取记录。')
                try:
                    row = save_effect(project, request.user, {**{k: item.get(k, '') for k in CONTEXT_FIELDS},
                        'data': {'kind': item.get('data_kind', 'estimate'), **{k: item.get(k) for k in numeric}},
                        'source': {k: item.get('source_'+k, '') for k in ('document', 'location', 'quote')},
                        'status': 'draft'})
                except ResearchError as exc:
                    raise ResearchError(f'CSV 第 {index} 行：{exc}') from exc
                rows.append(row.pk)
            if not rows:
                raise ResearchError('CSV 没有数据行。')
    except (UnicodeDecodeError, csv.Error) as exc:
        raise ResearchError('无法读取 CSV，请使用 UTF-8 编码并检查字段格式。') from exc
    return Response({'created_ids': rows, 'count': len(rows), 'status': 'draft',
        'message': '已导入为待审核记录；导入不代表原文或数值已核实。'}, status=201)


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
    row = SearchStrategy.objects.create(project=project, created_by=request.user, snapshot=snapshot)
    return Response({'id': row.pk, 'snapshot': snapshot, 'created_at': row.created_at}, status=201)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@boundary
def strategy_action(request, action):
    from .strategy import annotate_terms, compile_strategy, suggest, mesh_lookup, preview, verify_mesh_candidates
    project = project_for(request)
    if action == 'translate-terms':
        return Response({'translations': annotate_terms(
            request.data.get('terms'), request.data.get('definition', ''), translate=True)})
    if action == 'annotate':
        return Response({'annotations': annotate_terms(request.data.get('terms'), request.data.get('definition', ''))})
    if action == 'verify-mesh':
        return Response({'items': verify_mesh_candidates(request.data.get('candidates'))})
    if action == 'suggest-group':
        if not isinstance(request.data.get('concept'), str) or not request.data['concept'].strip():
            raise ResearchError('请先填写本组的概念名称。')
        from .prompts import active_config
        config, revision = active_config(project)
        options = {'config': config} if revision else {}
        if 'definition' in request.data:
            options['definition'] = request.data['definition']
        result = suggest(request.data.get('topic', ''), concept=request.data['concept'], **options)
        return Response({**result, 'prompt_revision': revision})
    if action == 'suggest':
        from .prompts import active_config
        config, revision = active_config(project)
        options = {'config': config} if revision else {}
        if 'decomposition_mode' in request.data:
            options['mode'] = request.data['decomposition_mode']
        result = suggest(request.data.get('topic'), **options)
        return Response({**result, 'prompt_revision': revision})
    if action == 'mesh':
        return Response({'items': mesh_lookup(request.data.get('label'))})
    snapshot = compile_strategy(request.data)
    if action == 'compile':
        return Response(snapshot)
    if action == 'preview':
        if request.data.get('final_only') is True:
            return Response({'final': preview(snapshot['query'])})
        return Response({'base': preview(snapshot['base_query']),
            'final': preview(snapshot['query']) if snapshot['study_types'] else None})
    raise ResearchError('未知操作。', status=404)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@boundary
def cancel_search(request, run_id):
    row = visible(LiteratureSearch, request, run_id)
    changed = LiteratureSearch.objects.filter(pk=row.pk, status__in=['pending', 'running']).update(
        status='cancelled', error='用户已停止获取；已保存的记录仍可查看。', finished_at=timezone.now())
    if not changed:
        raise ResearchError('该任务已结束。', status=409)
    row.refresh_from_db()
    return Response(search_payload(row))


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
@boundary
def prompt_settings(request):
    from .models import ResearchPromptVersion
    from .prompts import DEFAULTS, validate_config
    project = project_for(request)
    if request.method == 'POST':
        config = validate_config(request.data.get('config'))
        row = ResearchPromptVersion.objects.create(project=project, created_by=request.user, config=config)
        return Response({'id': row.pk, 'config': row.config, 'created_at': row.created_at}, status=201)
    rows = ResearchPromptVersion.objects.filter(project=project).order_by('-pk')[:20]
    return Response({'defaults': DEFAULTS, 'versions': [
        {'id': row.pk, 'config': row.config, 'created_at': row.created_at} for row in rows]})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@boundary
def prompt_debug(request, action):
    from .prompts import validate_config, render_prompt
    from .strategy import suggest
    project_for(request)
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
        return Response(suggest(topic, concept=concept, config=config, debug=True))
    raise ResearchError('未知操作。', status=404)
