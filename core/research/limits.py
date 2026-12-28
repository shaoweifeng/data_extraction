"""Operational budgets, with defaults usable without adding environment variables."""
from django.conf import settings


def budget():
    return {
        'max_records': settings.LITERATURE_SEARCH_MAX_RECORDS,
        'global_running': settings.LITERATURE_SEARCH_GLOBAL_RUNNING,
        'global_pending': settings.LITERATURE_SEARCH_GLOBAL_PENDING,
        'user_pending': settings.LITERATURE_SEARCH_USER_PENDING,
        'queue_seconds': 900, 'run_seconds': settings.LITERATURE_SEARCH_RUN_SECONDS,
        'heartbeat_seconds': 120, 'response_bytes': 8 * 1024 * 1024, 'requests': 2000,
        # Multi-group JSON includes bilingual annotations; keep the token,
        # response-byte and child-process budgets consistent.
        'ai_seconds': 180, 'ai_output_tokens': 32768, 'ai_input_bytes': 48000,
        'ai_response_bytes': 512 * 1024, 'ai_runner_bytes': 2 * 1024 * 1024,
    }
