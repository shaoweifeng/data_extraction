"""Metered, idempotent search assistance using the platform provider/ledger/slot services."""
import hashlib
import logging
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path
from contextvars import ContextVar
from dataclasses import asdict
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from core.ai import AIUsageContext, AIUsageSettlementService, TokenUsageAccumulator, is_unlimited_ai_user
from core.ai.billing_calculator import RateSnapshot, calculate_task_pricing
from core.ai.providers import provider_is_configured
from core.models import Task
from core.models_billing import ModelBillingRate
from core.services.ai_models_config import get_model_config
from core.services.credit_ledger_service import reserve_credits, reservation_key_for_task, release_task_reservation, CreditLedgerError
from core.services import concurrency_service as slots
from core.services.storage_quota_service import enforce_user_storage_quota, StorageQuotaExceeded
from .errors import ResearchError
from .limits import budget
from .models import ResearchAICall
from .runtime import resource_lock, finish_task, adjust_storage, report_recovery

_context = ContextVar('search_ai_call', default=None)


def _digest(value):
    try:
        return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
            separators=(',', ':'), allow_nan=False).encode()).hexdigest()
    except (TypeError, ValueError) as exc:
        raise ResearchError('请求正文必须是有效 JSON。') from exc


def _rates():
    version = settings.MODEL_WEIGHTED_BILLING_PRICING_VERSION
    statuses = ['published'] + (['draft'] if settings.MODEL_WEIGHTED_BILLING_ALLOW_DRAFT else [])
    rows = ModelBillingRate.objects.filter(version=version, status__in=statuses)
    rates = [{key: str(value) if isinstance(value, Decimal) else value
              for key, value in asdict(RateSnapshot.from_model(row)).items()} for row in rows]
    if not rates:
        raise ResearchError('模型费率不可用，请联系管理员。', code='search_rates_unavailable', status=503)
    return version, rates


def _rate_objects(rates):
    return [RateSnapshot(**{key: Decimal(value) if key.endswith('_per_million') else value
                           for key, value in row.items()}) for row in rates]


def _invoke_provider(model_id, config, prompt):
    # subprocess.run terminates and waits for the child on timeout, including thread-pool workers.
    # This adds a wall-clock boundary around the standard provider's HTTP read timeout.
    try:
        result = subprocess.run([sys.executable, '-m', 'core.research.provider_runner'],
            input=json.dumps({'model_id': model_id, 'config': config, 'prompt': prompt}),
            capture_output=True, text=True, timeout=budget()['ai_seconds'], cwd=str(Path(__file__).resolve().parents[2]),
            env={**os.environ, 'DJANGO_SETTINGS_MODULE': os.environ.get('DJANGO_SETTINGS_MODULE', 'platform_backend.settings')})
        if result.returncode or len(result.stdout.encode('utf-8')) > budget()['ai_runner_bytes']:
            raise ValueError('provider failed')
        body = json.loads(result.stdout)
        if not isinstance(body, dict):
            raise ValueError('invalid provider response')
        return body.get('response'), body.get('usage')
    except (subprocess.TimeoutExpired, OSError, ValueError) as exc:
        raise ResearchError('模型请求超时或异常，未自动重试，请核对后重试。', code='search_provider_unknown', status=502) from exc


def call_ai(prompt):
    row = _context.get()
    if row is None:
        raise ResearchError('AI 调用缺少用户和项目上下文。', code='search_ai_context_required', status=403)
    if row.usage or row.prompt_sha256:
        raise ResearchError('单次辅助操作不能重复调用模型。', status=409)
    limits = budget()
    data = row.operation_snapshot.get('payload', {})
    if row.action in ('annotate', 'translate-terms'):
        # Bound both the reservation and actual generation by the same limit.
        limits['ai_output_tokens'] = min(32768, 1024 + 384 * len(data['terms']))
    elif row.action == 'suggest-group' or (row.action == 'prompt-test' and data.get('mode') == 'concept'):
        limits['ai_output_tokens'] = 8192
    size = len(prompt.encode('utf-8'))
    if size > limits['ai_input_bytes']:
        raise ResearchError('提示词超过单次输入预算，请精简后重试。', code='search_prompt_too_large', status=400)
    config = get_model_config(row.model_id)
    row.prompt_sha256 = hashlib.sha256(prompt.encode()).hexdigest()
    row.prompt = prompt
    row.save(update_fields=['prompt_sha256', 'prompt'])
    estimate_call = {'model_id': config['id'], 'provider': config['provider'], 'provider_model': '',
        'region': config.get('region', ''), 'service_tier': config.get('service_tier', 'standard'),
        'input_tokens': max(1, size), 'context_tokens': max(1, size), 'output_tokens': limits['ai_output_tokens'],
        'charge_bearer': 'user'}
    priced = calculate_task_pricing([estimate_call], _rate_objects(row.rates),
                                  pricing_version=row.task.config['billing_pricing_version'])
    if priced['task_credits'] is None:
        raise ResearchError('模型或输入区间没有匹配费率。', code='search_rate_unmatched', status=503)
    if not is_unlimited_ai_user(row.user):
        try:
            reserve_credits(row.user, max(1, priced['task_credits']), task=row.task,
                idempotency_key=reservation_key_for_task(row.task),
                pricing_version=row.task.config['billing_pricing_version'])
        except CreditLedgerError as exc:
            raise ResearchError('可用积分不足，无法预占本次 AI 操作额度。', code='insufficient_credits', status=402) from exc
    # The public executor acquires/releases the shared global/user lease before
    # entering this handler. Do not acquire a second lease in the domain layer.
    if not row.task.config.get('ai_slot_lease'):
        raise ResearchError('AI 操作缺少公共执行器的并发租约。', code='search_slots_unavailable', status=503)
    if not Task.objects.filter(pk=row.task_id, status='running').exists():
        raise ResearchError('AI 操作已被停止。', code='search_ai_stopped', status=409)
    config = {**config, 'timeout': limits['ai_seconds']-10, 'thinking_enabled': False,
              'max_output_tokens': limits['ai_output_tokens'],
              'reject_prompt_truncation': True, 'capture_finish_reason': True,
              'response_format': {'type': 'json_object'}}
    response, usage = _invoke_provider(row.model_id, config, prompt)
    row.usage, row.response = usage or {}, response if isinstance(response, str) else ''
    row.save(update_fields=['usage', 'response'])  # Journal BEFORE protocol/JSON validation.
    if not usage or not usage.get('call_details') or not (usage.get('total') or usage.get('total_tokens')):
        raise ResearchError('模型未返回可审计用量，本次不发布结果、不扣积分。', code='search_usage_missing', status=502)
    if usage.get('finish_reason') in ('length', 'max_tokens'):
        raise ResearchError(f'模型因输出长度上限提前结束（本次请求上限 {limits["ai_output_tokens"]} tokens），结果可能不完整，未发布建议。请减少一次生成的概念组或词条数后重试。',
                            code='search_output_truncated', status=502)
    if not row.response:
        raise ResearchError('模型未返回回答正文，请重试或更换模型。', code='search_response_invalid', status=502)
    if len(row.response.encode('utf-8')) > limits['ai_response_bytes']:
        raise ResearchError('模型回答超过单次响应大小预算（512 KiB），未截取或发布建议，请减少一次生成的概念组或词条数。',
                            code='search_response_too_large', status=502)
    return row.response, row.usage, row.model_id


def settle_call(row, *, platform_borne=False):
    usage = dict(row.usage or {})
    if platform_borne:
        usage['call_details'] = [{**detail, 'charge_bearer': 'platform'} for detail in usage.get('call_details', [])]
        row.usage = usage
        row.save(update_fields=['usage'])
    total = TokenUsageAccumulator()
    total.add(usage, row.model_id)
    if not total.total_tokens or not usage.get('call_details'):
        release_task_reservation(row.task, reason='检索辅助未产生已知可审计用量')
        return {'credits_consumed': 0}
    return AIUsageSettlementService.settle(AIUsageContext(feature='search_ai', user=row.user,
        project=row.project, task=row.task, model_ids=[row.model_id], idempotency_key=f'search-ai-settle:{row.pk}',
        pricing_version=row.task.config['billing_pricing_version'], rate_snapshots=_rate_objects(row.rates)), total)


def execute_ai(*, user, project, action, payload, request_key=None, operation_snapshot=None):
    """Admit and enqueue one operation. Provider execution belongs to the public worker."""
    supplied_model = payload.get('model_id')
    if supplied_model is not None and not isinstance(supplied_model, str):
        raise ResearchError('模型编号无效。')
    model_id = supplied_model or settings.LITERATURE_SEARCH_AI_MODEL_ID
    if not isinstance(model_id, str) or len(model_id) > 100:
        raise ResearchError('模型编号无效。')
    key = request_key or uuid.uuid4().hex
    if not isinstance(key, str) or not 1 <= len(key) <= 128:
        raise ResearchError('请求编号应为 1～128 字符。')
    scoped_key = f'search-ai:{user.pk}:' + hashlib.sha256(key.encode()).hexdigest()
    # Replay depends on the original request, not on later changes to the default model.
    fingerprint = _digest({'project': project.pk, 'action': action, 'payload': payload})
    with transaction.atomic():
        resource_lock('ai-admission')
        existing = ResearchAICall.objects.select_for_update().filter(idempotency_key=scoped_key).first()
        if existing:
            if existing.fingerprint != fingerprint:
                raise ResearchError('同一请求编号不能用于不同操作。', status=409)
            if existing.status == 'completed':
                return existing.result
            if existing.status in ('pending', 'running', 'settling'):
                return pending_payload(existing)
            raise ResearchError(existing.error_message or '该请求已结束，请使用新的请求编号重试。',
                                code=existing.error_code or 'search_ai_finished', status=existing.http_status or 409)
        resource_lock('storage')
        get_user_model().objects.select_for_update().get(pk=user.pk)
        if not (settings.MODEL_WEIGHTED_BILLING_ENABLED and settings.CREDIT_BATCH_LEDGER_ENABLED and settings.BILLING_RESERVATION_ENABLED):
            raise ResearchError('AI 辅助需要平台统一计费和积分预占配置。', code='search_billing_unavailable', status=503)
        model_config = get_model_config(model_id)
        if not model_config:
            raise ResearchError('模型编号不存在。', code='search_model_invalid', status=400)
        model_id = model_config['id']
        if not provider_is_configured(model_id):
            raise ResearchError('所选模型未配置，暂时不能调用。', code='search_model_unavailable', status=503)
        owner = get_user_model().objects.select_for_update().get(pk=project.owner_id)
        from core.models import Project
        Project.objects.select_for_update().get(pk=project.pk)
        try:
            enforce_user_storage_quota(owner, 1024*1024)
        except StorageQuotaExceeded as exc:
            raise ResearchError('项目所属账户' + str(exc), code=exc.code, status=413) from exc
        version, rates = _rates()
        snapshot = {**(operation_snapshot or {}), 'payload': payload}
        if len(json.dumps(snapshot, ensure_ascii=False).encode()) > 256*1024:
            raise ResearchError('AI 操作输入超过存储预算，请精简后重试。', status=413)
        from core.workflow.services import task_launcher
        task = task_launcher.create_step_task(project.pk, 'search_ai', user.pk,
            {'model_ids': [model_id], 'billing_pricing_version': version, 'action': action}, exclusive=False)
        row = ResearchAICall.objects.create(project=project, user=user, task=task, idempotency_key=scoped_key,
            fingerprint=fingerprint, model_id=model_id, action=action, rates=rates,
            status='pending', operation_snapshot=snapshot, storage_bytes=1024*1024)
        adjust_storage(row.storage_bytes)
        from core.services.task_service import log_task_start
        log_task_start(project.pk, task.task_type, task.pk, user)
    try:
        task_launcher.dispatch_step_task(task)
    except Exception as exc:
        ResearchAICall.objects.filter(pk=row.pk, status='pending').update(status='failed',
            error_code='search_dispatch_failed', error_message='后台任务派发失败，请检查 Worker 后重试。',
            http_status=503, finished_at=timezone.now())
        raise ResearchError('后台任务不可用，请启动 Redis 和 Celery Worker。', code='search_dispatch_failed', status=503) from exc
    return pending_payload(row)


def pending_payload(row):
    return {'call_id': row.pk, 'task_id': row.task_id, 'status': row.status}


def run_ai_task(task_id):
    row = ResearchAICall.objects.select_related('task', 'user', 'project').get(task_id=task_id)
    if row.status != 'pending':
        raise ResearchError('该 AI 操作已认领或结束，不会再次调用模型。', code='search_ai_finished', status=409)
    if not ResearchAICall.objects.filter(pk=row.pk, status='pending').update(status='running'):
        raise ResearchError('AI 操作已停止，不会再次调用模型。', code='search_ai_stopped', status=409)
    row.status = 'running'
    return _run_ai(row, lambda: _operation(row))


def _operation(row):
    from core.services.access_policy import ProjectAccessPolicy
    from .strategy import suggest, annotate_terms
    from .prompts import validate_config
    if not row.user or not row.user.is_active:
        raise ResearchError('执行用户已停用。', status=403)
    ProjectAccessPolicy.require_project(row.user, row.project_id)
    saved = row.operation_snapshot
    data = saved['payload']
    if row.action in ('annotate', 'translate-terms'):
        translate = row.action == 'translate-terms'
        value = annotate_terms(data.get('terms'), data.get('definition', ''), **({'translate': True} if translate else {}))
        return {'translations' if translate else 'annotations': value}
    config = saved.get('prompt_config')
    if row.action == 'prompt-test':
        if not ProjectAccessPolicy.can_configure_screening_prompt(row.user):
            raise ResearchError('当前用户无权调试提示词。', status=403)
        return suggest(data.get('topic', ''), concept=data.get('concept') if data.get('mode') == 'concept' else None,
            config=validate_config(config), debug=True)
    options = {'config': config} if config else {}
    if row.action == 'suggest-group':
        if 'definition' in data:
            options['definition'] = data['definition']
        result = suggest(data.get('topic', ''), concept=data['concept'], **options)
    elif row.action == 'suggest':
        if 'decomposition_mode' in data:
            options['mode'] = data['decomposition_mode']
        result = suggest(data.get('topic'), **options)
    else:
        raise ResearchError('未知 AI 操作。')
    return {**result, 'prompt_revision': saved.get('prompt_revision')}


def _run_ai(row, operation):
    version = row.task.config['billing_pricing_version']
    token = _context.set(row)
    failure = None
    result = None
    try:
        result = operation()
        if result.get('parse_error'):
            raise ResearchError('模型输出未通过格式校验，本次不扣积分。', code='search_protocol_invalid', status=502)
    except ResearchError as exc:
        failure = exc
    except Exception:
        failure = ResearchError('AI 操作异常，请稍后重试。', code='search_ai_failed', status=502)
    finally:
        _context.reset(token)
    # Save the parsed result and intended outcome before attempting ledger settlement.
    # Recovery can finish a successful request without billing for a lost result.
    ResearchAICall.objects.filter(pk=row.pk, status='running').update(
        result=result if result and not failure else {}, error_code=failure.code if failure else '',
        error_message=str(failure) if failure else '', http_status=failure.status if failure else 200)
    try:
        with transaction.atomic():
            resource_lock('storage')
            current = ResearchAICall.objects.select_for_update().select_related('task', 'project', 'user').get(pk=row.pk)
            old_size = current.storage_bytes
            stale = current.status not in ('running', 'settling') or current.task.status != 'running'
            if stale:
                failure = ResearchError('AI 操作已停止或过期，迟到结果不扣费。', code='search_ai_stopped', status=409)
            # Preserve already-received usage even after recovery; late work is platform-borne.
            if row.usage:
                current.usage = row.usage
                current.response = row.response
            stats = settle_call(current, platform_borne=bool(failure))
            result = {**(result or {}), 'billing': {'task_id': row.task_id, 'model_id': row.model_id,
                'credits_consumed': 0 if stats.get('is_unlimited') else stats.get('credits_consumed', 0),
                'is_unlimited': stats.get('is_unlimited', False), 'pricing_version': version}}
            current.result = result if not failure else {}
            current.status = 'failed' if failure else 'completed'
            current.error_code = failure.code if failure else ''
            current.error_message = str(failure) if failure else ''
            current.http_status = failure.status if failure else 200
            current.finished_at = timezone.now()
            current.storage_bytes = len(json.dumps({'result': current.result, 'usage': current.usage,
                'response': current.response, 'prompt': current.prompt, 'rates': current.rates,
                'task_result': current.task.result, 'operation_snapshot': current.operation_snapshot}, ensure_ascii=False).encode()) + 512
            current.save()
            adjust_storage(current.storage_bytes-old_size)
            finish_task(current.task, 'failed' if failure else 'completed', str(failure) if failure else '')
    except Exception:
        # Do not release a reservation when received usage still needs settlement.
        ResearchAICall.objects.filter(pk=row.pk).update(status='settling',
            error_code='search_settlement_pending', error_message='用量已记录，等待结算恢复。', http_status=503)
        raise ResearchError('模型用量已保存，正在恢复结算，请勿重复执行。', code='search_settlement_pending', status=503)
    if failure:
        raise failure
    return result


def recover_ai_calls(*, now=None, task_ids=None):
    now = now or timezone.now()
    cutoff = now-timedelta(seconds=budget()['ai_seconds']+60)
    count = 0
    active = ResearchAICall.objects.filter(status__in=('running', 'pending', 'settling'))
    if task_ids is None:
        active = active.filter(
            Q(status='pending', created_at__lt=now-timedelta(seconds=budget()['queue_seconds'])) |
            (Q(status__in=('running', 'settling')) &
             (Q(task__started_at__lt=cutoff) | Q(task__started_at__isnull=True, created_at__lt=cutoff))))
    else:
        active = active.filter(task_id__in=task_ids)
    for pk in active.values_list('pk', flat=True):
        try:
            with transaction.atomic():
                resource_lock('storage')
                row = ResearchAICall.objects.select_for_update().select_related('task', 'user', 'project').get(pk=pk)
                old_size = row.storage_bytes
                if row.status not in ('running', 'pending', 'settling'):
                    continue
                if task_ids is None:
                    # Recheck after the row lock: a queued call may have just
                    # started while maintenance was waiting for storage/rows.
                    anchor = row.created_at if row.status == 'pending' else row.task.started_at or row.created_at
                    seconds = budget()['queue_seconds'] if row.status == 'pending' else budget()['ai_seconds']+60
                    if anchor >= now-timedelta(seconds=seconds):
                        continue
                recover_result = bool(row.result) and row.error_code in ('', 'search_settlement_pending') and row.task.status == 'running'
                stats = settle_call(row, platform_borne=not recover_result)
                row.status, row.error_code = ('completed', '') if recover_result else ('failed', 'search_ai_interrupted')
                row.error_message, row.http_status, row.finished_at = ('', 200, now) if recover_result else ('AI 操作已中断，用量已核对；可使用新请求编号重试。', 409, now)
                if recover_result:
                    row.result['billing'] = {'task_id': row.task_id, 'model_id': row.model_id,
                        'credits_consumed': 0 if stats.get('is_unlimited') else stats.get('credits_consumed', 0),
                        'is_unlimited': stats.get('is_unlimited', False),
                        'pricing_version': row.task.config['billing_pricing_version']}
                row.storage_bytes = len(json.dumps({'usage': row.usage, 'response': row.response,
                    'result': row.result, 'rates': row.rates, 'prompt': row.prompt, 'task_result': row.task.result,
                    'operation_snapshot': row.operation_snapshot}).encode()) + 512
                row.save()
                adjust_storage(row.storage_bytes-old_size)
                finish_task(row.task, 'stopped' if row.task.status in ('stopping', 'stopped') else
                            'completed' if recover_result else 'failed', row.error_message)
                report_recovery(row.task, 'AI 结果已恢复并完成结算。' if recover_result else row.error_message)
                slots.release(row.task_id)
                count += 1
        except Exception:
            logging.getLogger(__name__).exception('检索 AI 结算恢复暂未完成 call=%s', pk)
    if task_ids is not None:
        return count
    old = ResearchAICall.objects.filter(finished_at__lt=now-timedelta(days=settings.LITERATURE_SEARCH_RETENTION_DAYS)).exclude(status='expired')
    for pk in old.values_list('pk', flat=True)[:1000].iterator():
        with transaction.atomic():
            resource_lock('storage')
            row = ResearchAICall.objects.select_for_update().get(pk=pk)
            old_size = row.storage_bytes
            row.result, row.response, row.prompt, row.status = {}, '', '', 'expired'
            row.operation_snapshot = {}
            row.error_code, row.error_message, row.http_status = 'search_ai_expired', 'AI 操作结果已过保留期限。', 410
            row.storage_bytes = len(json.dumps({'usage': row.usage, 'rates': row.rates, 'task_result': row.task.result}).encode()) + 512
            row.save(update_fields=['result', 'response', 'prompt', 'operation_snapshot', 'status', 'error_code', 'error_message', 'http_status', 'storage_bytes'])
            adjust_storage(row.storage_bytes-old_size)
    return count
