"""Expected initial-screening usage, not context/output limits.

v2 is calibrated against the authorized 2026-12-29 paired benchmark (37 records;
Qwen also returned 13 additional records). Counts are language-aware, so the
measured Chinese instruction overhead is not subtracted from English abstracts.
Cache is an expectation for a reusable instruction prefix across a whole task,
not an assumed percentage of every abstract and not a guarantee of a cache hit.
"""
from decimal import Decimal, ROUND_HALF_UP
import re

VERSION = 'screening-usage-v2'
RESERVE_FACTOR = Decimal('1.10')
PROFILES = {
    'deepseek-v4-flash': {'cjk': Decimal('0.75'), 'other': Decimal('0.25'),
                          'field_output': 50, 'prefix_reuse': Decimal('0.85')},
    'qwen3-7-flash': {'cjk': Decimal('0.84'), 'other': Decimal('0.25'),
                      'field_output': 25, 'prefix_reuse': Decimal('0')},
}
DEFAULT_PROFILE = {'cjk': Decimal('0.90'), 'other': Decimal('0.25'),
                   'field_output': 40, 'prefix_reuse': Decimal('0')}


def character_counts(text):
    cjk = len(re.findall(r'[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]', text))
    return {'cjk': cjk, 'other': max(0, len(text) - cjk)}


def model_workload(model_id, workload, reference_count):
    """Return per-sample expected calls; caller prices each sample's context tier."""
    profile = PROFILES.get(model_id, DEFAULT_PROFILE)
    def tokens(counts):
        value = (Decimal(counts['cjk']) * profile['cjk']
                 + Decimal(counts['other']) * profile['other'] + 8)
        return max(1, int(value.to_integral_value(rounding=ROUND_HALF_UP)))
    inputs = [tokens(sample) for sample in workload['character_samples']]
    fields = workload.get('field_count', 0)
    output = ((1500 if workload.get('thinking') else 80)
              + profile['field_output'] * fields)
    prefix = tokens(workload['shared_prefix_characters'])
    # Two cold starts across the task, then probabilistic reuse of instructions.
    # Short prefixes / one-paper tasks receive no automatic cache discount.
    warm_fraction = Decimal(max(0, reference_count - 2)) / Decimal(reference_count)
    cache = (int(prefix * profile['prefix_reuse'] * warm_fraction)
             if prefix >= 1024 else 0)
    return [{'input_tokens': value, 'output_tokens': output,
             'cache_read_tokens': min(value, cache)} for value in inputs]
