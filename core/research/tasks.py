import logging
from celery import shared_task
from django.utils import timezone
from .models import LiteratureSearch, MetaAnalysisRun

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


@shared_task(soft_time_limit=150, time_limit=180)
def analysis_task(run_id):
    from .analysis import execute_analysis
    from .errors import ResearchError
    if not MetaAnalysisRun.objects.filter(pk=run_id, status='pending').update(status='running'):
        return
    try:
        result = execute_analysis(MetaAnalysisRun.objects.get(pk=run_id))
        MetaAnalysisRun.objects.filter(pk=run_id).update(status='completed', result=result, finished_at=timezone.now())
    except Exception as exc:
        logger.exception('Meta analysis failed: %s', run_id)
        message = str(exc) if isinstance(exc, ResearchError) else '分析未完成，请检查环境或稍后重试。'
        MetaAnalysisRun.objects.filter(pk=run_id).update(status='failed', error=message, finished_at=timezone.now())
