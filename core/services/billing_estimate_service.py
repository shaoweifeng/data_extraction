"""Model-aware credit estimates built from the immutable billing-rate table."""

from __future__ import annotations

from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP

from django.conf import settings

from core.ai.billing_calculator import RateSnapshot, calculate_task_pricing
from core.services.ai_models_config import get_model_config
from core.fulltext.chunks import estimate_tokens
from core.services.screening_estimate_profile import (
    VERSION as SCREENING_ESTIMATE_VERSION, RESERVE_FACTOR as SCREENING_RESERVE_FACTOR,
    character_counts, model_workload,
)


FEATURE_BASELINES = {
    # Current screening benchmark: about 3,700 input and 60 output tokens/call.
    'ai_screen': {
        'calls_per_reference': 1,
        'input_tokens_per_call': 3700,
        'output_tokens_per_call': 60,
        'reserve_factor': SCREENING_RESERVE_FACTOR,
    },
    # QA V2 usually evaluates four domains separately.  The 25% reserve factor
    # reproduces the measured DeepSeek P75 of roughly 27 credits/model/article.
    'qa_eval': {
        'calls_per_reference': 4,
        'input_tokens_per_call': 5000,
        'output_tokens_per_call': 100,
        'reserve_factor': Decimal('1.25'),
    },
}

DISPLAY_MULTIPLIER_BASE_MODEL_ID = 'deepseek-v4-flash'


class BillingEstimateError(ValueError):
    pass


def _display_multiplier(value: Decimal) -> str:
    """Round public relative prices to 0.25×, with a readable 0.25× floor."""
    step = Decimal('0.25')
    rounded = (value / step).quantize(Decimal('1'), rounding=ROUND_HALF_UP) * step
    rounded = max(step, rounded)
    if rounded == rounded.to_integral_value():
        return f'{rounded:.1f}'
    if (rounded * 2) == (rounded * 2).to_integral_value():
        return f'{rounded:.1f}'
    return f'{rounded:.2f}'


def _rate_snapshots(pricing_version: str):
    from core.models_billing import ModelBillingRate

    statuses = ['published']
    if getattr(settings, 'MODEL_WEIGHTED_BILLING_ALLOW_DRAFT', False):
        statuses.append('draft')
    return [
        RateSnapshot.from_model(rate)
        for rate in ModelBillingRate.objects.filter(
            version=pricing_version,
            status__in=statuses,
        ).order_by('model_id', 'context_min_tokens')
    ]


def estimate_model_credits(
    ref_count: int,
    model_ids: list[str],
    *,
    feature: str = 'ai_screen',
    pricing_version: str | None = None,
    workload: dict | None = None,
) -> dict:
    """Return a model-level estimate and the conservative amount to reserve."""
    if feature not in FEATURE_BASELINES:
        raise BillingEstimateError(f'不支持的计费功能：{feature}')
    if ref_count <= 0:
        raise BillingEstimateError('文献数量必须大于 0')
    model_ids = list(dict.fromkeys(model_ids or []))
    if not model_ids:
        raise BillingEstimateError('至少选择一个模型')

    pricing_version = pricing_version or settings.MODEL_WEIGHTED_BILLING_PRICING_VERSION
    rates = _rate_snapshots(pricing_version)
    if not rates:
        raise BillingEstimateError(f'费率版本不可用：{pricing_version}')

    baseline = {**FEATURE_BASELINES[feature], **(workload or {})}
    calibrated = feature == 'ai_screen' and bool((workload or {}).get('character_samples'))
    if feature == 'ai_screen':
        baseline['reserve_factor'] = SCREENING_RESERVE_FACTOR

    def price_unit(model_id: str):
        config = get_model_config(model_id)
        if not config:
            raise BillingEstimateError(f'未知模型：{model_id}')
        samples = (model_workload(config['id'], workload, ref_count) if calibrated else [{
            'input_tokens': baseline['input_tokens_per_call'],
            'output_tokens': baseline['output_tokens_per_call'], 'cache_read_tokens': 0,
        }])
        calls = [{
            'provider': config['provider'], 'region': config.get('region', ''),
            'service_tier': config.get('service_tier', 'standard'),
            'model_id': config['id'], 'provider_model': '',
            'context_tokens': sample['input_tokens'], **sample,
            'cache_write_tokens': 0, 'charge_bearer': 'user',
        } for sample in samples for _ in range(baseline['calls_per_reference'])]
        priced = calculate_task_pricing(calls, rates, pricing_version=pricing_version)
        if priced['task_credits'] is None or priced['unknown_calls']:
            raise BillingEstimateError(f'模型 {model_id} 未匹配到可用费率')
        # Price every sampled context tier, then average money; never price just
        # the mean token count or round each article up to a full credit.
        raw = priced['raw_chargeable_credits'] / len(samples)
        metrics = {key: round(sum(sample[key] for sample in samples) / len(samples))
                   for key in ('input_tokens', 'output_tokens', 'cache_read_tokens')}
        return config, raw, metrics

    unit_rows = [price_unit(model_id) for model_id in model_ids]
    _, display_base_raw, _ = price_unit(DISPLAY_MULTIPLIER_BASE_MODEL_ID)

    base_raw = sum((raw for _, raw, _ in unit_rows), Decimal('0')) * ref_count
    reserve_raw = base_raw * baseline['reserve_factor']
    base_credits = int(base_raw.to_integral_value(rounding=ROUND_CEILING))
    reserve_credits = int(reserve_raw.to_integral_value(rounding=ROUND_CEILING))
    breakdown = []
    for config, unit_raw, metrics in unit_rows:
        model_base = unit_raw * ref_count
        model_reserve = model_base * baseline['reserve_factor']
        multiplier = unit_raw / display_base_raw if display_base_raw else Decimal('1')
        breakdown.append({
            'model_id': config['id'],
            'model_name': config['name'],
            'unit_credits': str(unit_raw.quantize(Decimal('0.001'))),
            'multiplier': _display_multiplier(multiplier),
            'base_credits': int(model_base.to_integral_value(rounding=ROUND_CEILING)),
            'reserve_credits': int(model_reserve.to_integral_value(rounding=ROUND_CEILING)),
            'expected_input_tokens': metrics['input_tokens'],
            'expected_output_tokens': metrics['output_tokens'],
            'expected_cache_read_tokens': metrics['cache_read_tokens'],
        })
    return {
        'feature': feature,
        'ref_count': ref_count,
        'pricing_version': pricing_version,
        'base_credits': base_credits,
        'expected_credits': base_credits,
        'estimation_version': SCREENING_ESTIMATE_VERSION if calibrated else 'feature-baseline',
        'overage_policy': ('platform_covers_above_hold' if feature == 'ai_screen' and getattr(settings, 'BILLING_RESERVATION_ENABLED', False) else None),
        'reserve_credits': max(1, reserve_credits),
        'reserve_factor': str(baseline['reserve_factor']),
        'models': breakdown,
    }


def screening_workload(project, *, thinking=False, criteria=None, prompt_template=None, fields=None):
    """Sample evenly across the current corpus without reading every abstract."""
    from types import SimpleNamespace
    import logging
    from core.models import StageStep
    from core.screening.models import ScreeningCorpus
    from core.screening.services.screening_run_service import (
        run_input_references, _current_dedup_run, reference_entry,
    )
    from core.screening.services.prompt_builder import ScreeningPromptBuilder
    from core.executors.ai_providers.openai_compatible import OpenAICompatibleProvider

    corpus = ScreeningCorpus.objects.filter(project=project).first()
    if not corpus or not corpus.active_reference_count:
        return None
    references = run_input_references(corpus, _current_dedup_run(corpus))
    count = references.count()
    if not count:
        return None
    steps = {step.step_key: step for step in StageStep.objects.filter(
        stage__project=project, stage__stage_key='SCREEN_1',
        step_key__in=('criteria', 'field_extraction'),
    )}
    if criteria is None:
        criteria = (steps.get('criteria').metadata or {}).get('criteria', []) if steps.get('criteria') else []
    if fields is None:
        fields = (steps.get('field_extraction').metadata or {}).get('fields', []) if steps.get('field_extraction') else []
    handler = SimpleNamespace(project_obj=project, logger=logging.getLogger(__name__),
        executor=SimpleNamespace(get_previous_step=lambda key: steps.get(key)))
    template = prompt_template if prompt_template is not None else ScreeningPromptBuilder(handler)._get_prompt_template()
    criteria_text = '\n'.join(f'{i+1}. {value}' for i, value in enumerate(criteria))
    sample_count = min(32, count)
    total = 0
    samples = []
    for index in range(sample_count):
        offset = index * (count - 1) // max(1, sample_count - 1)
        entry = reference_entry(references[offset])
        prompt = OpenAICompatibleProvider._render_screening_prompt(template,
            screening_criteria=criteria_text,
            literature_record=OpenAICompatibleProvider._literature_record_json(entry))
        total += estimate_tokens(prompt) + 32
        samples.append(character_counts(prompt))
    return {
        'input_tokens_per_call': (total + sample_count - 1) // sample_count,
        'output_tokens_per_call': 1500 if thinking else 80 + 65 * len(fields),
        'reserve_factor': SCREENING_RESERVE_FACTOR,
        'estimation_version': SCREENING_ESTIMATE_VERSION,
        'character_samples': samples,
        'shared_prefix_characters': character_counts(
            OpenAICompatibleProvider._render_screening_prompt(
                template.partition('{literature_record}')[0],
                screening_criteria=criteria_text, literature_record='')),
        'field_count': len({str(field.get('name') or '').strip() for field in fields
                            if isinstance(field, dict) and str(field.get('name') or '').strip()}),
        'thinking': thinking,
    }
