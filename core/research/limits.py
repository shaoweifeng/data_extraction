"""Operational budgets, with defaults usable without adding environment variables."""
from django.conf import settings


def budget():
    return {
        'max_records': min(settings.SCREENING_IMPORT_MAX_REFERENCES, settings.LITERATURE_SEARCH_MAX_RECORDS),
        'global_running': settings.LITERATURE_SEARCH_GLOBAL_RUNNING,
        'global_pending': settings.LITERATURE_SEARCH_GLOBAL_PENDING,
        'user_pending': settings.LITERATURE_SEARCH_USER_PENDING,
        'queue_seconds': 900, 'run_seconds': settings.LITERATURE_SEARCH_RUN_SECONDS,
        'heartbeat_seconds': 120, 'response_bytes': 8 * 1024 * 1024,
        'network_bytes': 256 * 1024 * 1024, 'requests': 2000,
        'run_storage_bytes': settings.LITERATURE_SEARCH_RUN_STORAGE_MB * 1024 * 1024,
        'global_storage_bytes': settings.LITERATURE_SEARCH_GLOBAL_STORAGE_MB * 1024 * 1024,
        'ai_seconds': 45, 'ai_output_tokens': 4096, 'ai_input_bytes': 48000,
        'ai_rate_per_minute': 6, 'ai_pending_per_user': 2,
    }
