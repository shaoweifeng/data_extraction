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
from django.db.models import Sum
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
from .runtime import resource_lock, finish_task, throttle, global_storage, adjust_storage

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
        if result.returncode or len(result.stdout.encode('utf-8')) > 256*1024:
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
    try:
        acquired = slots.try_acquire(row.task_id, 1, user_id=row.user_id,
                                    user_limit=slots.get_user_concurrency(row.user), strict=True,
                                    lease_seconds=limits['ai_seconds']+60, enqueue=False)
    except RuntimeError as exc:
        raise ResearchError('AI 并发服务不可用，请稍后重试。', code='search_slots_unavailable', status=503) from exc
    if not acquired:
        raise ResearchError('当前 AI 并发额度已占满，请等待已有任务完成。', code='search_ai_slots_full', status=429)
    row.task.config = {**row.task.config, 'ai_slot_lease': {'slots': 1, 'user_id': row.user_id}}
    row.task.save(update_fields=['config'])
    if not Task.objects.filter(pk=row.task_id, status='running').exists():
        raise ResearchError('AI 操作已被停止。', code='search_ai_stopped', status=409)
    config = {**config, 'timeout': 35, 'thinking_enabled': False, 'max_output_tokens': limits['ai_output_tokens'],
              'reject_prompt_truncation': True}
    response, usage = _invoke_provider(row.model_id, config, prompt)
    row.usage, row.response = usage or {}, response if isinstance(response, str) else ''
    row.save(update_fields=['usage', 'response'])  # Journal BEFORE protocol/JSON validation.
    if not usage or not usage.get('call_details') or not (usage.get('total') or usage.get('total_tokens')):
        raise ResearchError('模型未返回可审计用量，本次不发布结果、不扣积分。', code='search_usage_missing', status=502)
    if not row.response or len(row.response.encode('utf-8')) > 65536:
        raise ResearchError('模型响应为空或超过输出预算，请重试。', code='search_response_invalid', status=502)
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


def execute_ai(*, user, project, action, payload, operation, request_key=None):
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
                raise ResearchError('此 AI 请求正在执行，请勿重复提交。', code='search_ai_in_progress', status=409)
            raise ResearchError(existing.error_message or '该请求已结束，请使用新的请求编号重试。',
                                code=existing.error_code or 'search_ai_finished', status=existing.http_status or 409)
        throttle(user, 'ai', budget()['ai_rate_per_minute'])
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
        if ResearchAICall.objects.filter(user=user, status__in=('pending', 'running', 'settling')).count() >= budget()['ai_pending_per_user']:
            raise ResearchError('当前已有 AI 辅助操作进行中。', code='search_ai_busy', status=429)
        owner = get_user_model().objects.select_for_update().get(pk=project.owner_id)
        from core.models import Project
        Project.objects.select_for_update().get(pk=project.pk)
        stored = global_storage()
        if stored + 1024*1024 > budget()['global_storage_bytes']:
            raise ResearchError('检索存储预算已满，请清理无用项目后重试。', code='search_storage_limit', status=413)
        try:
            enforce_user_storage_quota(owner, 1024*1024)
        except StorageQuotaExceeded as exc:
            raise ResearchError(str(exc), code=exc.code, status=413) from exc
        version, rates = _rates()
        task = Task.objects.create(project=project, created_by=user, task_type='search_ai', status='running',
            started_at=timezone.now(), config={'model_ids': [model_id], 'billing_pricing_version': version})
        row = ResearchAICall.objects.create(project=project, user=user, task=task, idempotency_key=scoped_key,
            fingerprint=fingerprint, model_id=model_id, action=action, rates=rates, status='running', storage_bytes=1024*1024)
        adjust_storage(row.storage_bytes)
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
                'task_result': current.task.result}, ensure_ascii=False).encode()) + 512
            current.save()
            adjust_storage(current.storage_bytes-old_size)
            finish_task(current.task, 'failed' if failure else 'completed', str(failure) if failure else '')
    except Exception:
        # Do not release a reservation when received usage still needs settlement.
        ResearchAICall.objects.filter(pk=row.pk).update(status='settling',
            error_code='search_settlement_pending', error_message='用量已记录，等待结算恢复。', http_status=503)
        raise ResearchError('模型用量已保存，正在恢复结算，请勿重复执行。', code='search_settlement_pending', status=503)
    finally:
        slots.release(row.task_id)
    if failure:
        raise failure
    return result


def recover_ai_calls(*, now=None, task_ids=None):
    now = now or timezone.now()
    cutoff = now-timedelta(seconds=budget()['ai_seconds']+60)
    count = 0
    active = ResearchAICall.objects.filter(status__in=('running', 'pending', 'settling'))
    active = active.filter(created_at__lt=cutoff) if task_ids is None else active.filter(task_id__in=task_ids)
    for pk in active.values_list('pk', flat=True):
        try:
            with transaction.atomic():
                resource_lock('storage')
                row = ResearchAICall.objects.select_for_update().select_related('task', 'user', 'project').get(pk=pk)
                old_size = row.storage_bytes
                if row.status not in ('running', 'pending', 'settling'):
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
                    'result': row.result, 'rates': row.rates, 'prompt': row.prompt, 'task_result': row.task.result}).encode()) + 512
                row.save()
                adjust_storage(row.storage_bytes-old_size)
                finish_task(row.task, 'stopped' if row.task.status in ('stopping', 'stopped') else
                            'completed' if recover_result else 'failed', row.error_message)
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
            row.error_code, row.error_message, row.http_status = 'search_ai_expired', 'AI 操作结果已过保留期限。', 410
            row.storage_bytes = len(json.dumps({'usage': row.usage, 'rates': row.rates, 'task_result': row.task.result}).encode()) + 512
            row.save(update_fields=['result', 'response', 'prompt', 'status', 'error_code', 'error_message', 'http_status', 'storage_bytes'])
            adjust_storage(row.storage_bytes-old_size)
    return count
