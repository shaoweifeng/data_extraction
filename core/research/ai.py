"""AI integration boundary; stage 3 will connect metered platform calls."""
from .errors import ResearchError


def call_ai(prompt):
    """Never fall back to the source branch's unmetered provider calls."""
    raise ResearchError(
        'AI 检索辅助正在接入积分与并发管理，暂未开放；可手动编辑检索策略。',
        code='search_ai_not_ready', status=503,
    )
