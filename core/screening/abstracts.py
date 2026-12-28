"""Shared abstract handling for reference import, diagnostics and screening."""

_MISSING = frozenset({
    '', 'n/a', 'na', 'none', 'null', 'not available', 'no abstract',
    'no abstract available', '未提供', '原始记录未提供', '无摘要', '暂无摘要',
})


def is_missing_abstract(value: object) -> bool:
    """Match whole placeholders only, never a phrase inside an abstract."""
    return str(value or '').strip().casefold() in _MISSING


def first_abstract(*values) -> str | None:
    """Prefer the primary abstract over alternate exports or translations."""
    for value in values:
        parts = value if isinstance(value, (list, tuple)) else [value]
        for part in parts:
            if isinstance(part, str) and not is_missing_abstract(part):
                return part.strip()
    return None
