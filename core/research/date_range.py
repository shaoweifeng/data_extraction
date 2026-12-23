"""Validated, reproducible PubMed publication-date constraints."""
import re
from datetime import date
from .errors import ResearchError


def normalize_date_range(value=None):
    if value is None:
        return {}
    if not isinstance(value, dict) or set(value) - {'from', 'to'}:
        raise ResearchError('发表日期范围格式无效。')
    result = {}
    for key in ('from', 'to'):
        raw = value.get(key, '')
        if not isinstance(raw, str):
            raise ResearchError('发表日期须为 YYYY-MM-DD 格式。')
        if not raw:
            continue
        try:
            if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', raw):
                raise ValueError()
            parsed = date.fromisoformat(raw)
            if not 1000 <= parsed.year <= 3000:
                raise ValueError()
        except ValueError as exc:
            raise ResearchError('请填写有效发表日期（1000–3000 年，YYYY-MM-DD）。') from exc
        result[key] = raw
    if result.get('from', '') > result.get('to', '9999-12-31'):
        raise ResearchError('开始日期不能晚于结束日期。')
    return result


def apply_date_range(query, value=None):
    dates = normalize_date_range(value)
    if not dates or not query.strip():
        return query.strip()
    start = dates.get('from', '1000-01-01').replace('-', '/')
    end = dates.get('to', '3000-12-31').replace('-', '/')
    result = f'({query.strip()}) AND ("{start}"[dp] : "{end}"[dp])'
    if len(result) > 5000:
        raise ResearchError('添加日期后的检索式超过 5000 字符，请精简词条。')
    return result
