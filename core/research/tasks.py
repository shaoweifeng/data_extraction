"""Bounded search workers; capacity waits never occupy a worker thread indefinitely."""
import logging
from celery import shared_task
from django.utils import timezone
from .models import LiteratureSearch

logger = logging.getLogger(__name__)


@shared_task(bind=True, acks_late=True, max_retries=None)
def search_task(self, run_id):
    from .runtime import claim_search, finish_task
    from .search import run_search
    run, acquired = claim_search(run_id)
    if acquired is None:
        raise self.retry(countdown=5)
    if not acquired:
        return
    try:
        run_search(run)
    except Exception:
        logger.exception('文献检索失败 run=%s，已获取记录保留', run_id)
        # Covers exceptions before run_search's own finally was entered.
        changed = LiteratureSearch.objects.filter(pk=run_id, status='running',
            execution_token=run.execution_token).update(status='partial' if run.retrieved else 'failed',
                error=run.error or '检索执行异常，已获取记录保留，请重试。', finished_at=timezone.now())
        if changed:
            finish_task(run.task, 'failed', run.error or '检索执行异常')


@shared_task
def maintain_searches():
    from .runtime import recover_and_cleanup, reconcile_storage
    from .ai import recover_ai_calls
    reconcile_storage()
    result = recover_and_cleanup()
    result['recovered_ai'] = recover_ai_calls()
    return result
