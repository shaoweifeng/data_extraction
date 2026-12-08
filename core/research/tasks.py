import logging
from celery import shared_task
from .models import LiteratureSearch

logger = logging.getLogger(__name__)


@shared_task(soft_time_limit=86400, time_limit=87000)
def search_task(run_id):
    from .search import run_search
    if not LiteratureSearch.objects.filter(pk=run_id, status='pending').update(status='running'):
        return
    try:
        run_search(LiteratureSearch.objects.get(pk=run_id))
    except Exception:
        logger.exception('Literature search failed: %s', run_id)
