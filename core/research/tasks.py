"""Compatibility delivery and bounded search maintenance tasks."""
from celery import shared_task
from .models import LiteratureSearch


@shared_task(bind=True, acks_late=True, max_retries=None)
def search_task(self, run_id):
    # Compatibility for already queued messages from older releases. All new
    # requests dispatch execute_async_step through the public task launcher.
    from core.workflow.services.task_launcher import dispatch_step_task
    run = LiteratureSearch.objects.select_related('task').get(pk=run_id)
    if run.task and run.task.status in ('pending', 'queuing'):
        dispatch_step_task(run.task)


@shared_task
def maintain_searches():
    from .runtime import recover_and_cleanup, reconcile_storage
    from .ai import recover_ai_calls
    reconcile_storage()
    result = recover_and_cleanup()
    result['recovered_ai'] = recover_ai_calls()
    return result
