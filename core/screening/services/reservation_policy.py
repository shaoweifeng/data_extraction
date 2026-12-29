"""Keep one fixed whole-run hold across pause/resume; settle before abandonment."""
from django.db import transaction
from django.core.exceptions import PermissionDenied
from core.models import Project
from core.models_billing import CreditReservation
from core.screening.models import ScreeningRun
from core.screening.services.screening_run_service import ScreeningRunError


def bind_run_hold(run, task):
    hold = CreditReservation.objects.filter(task=task, user_charge_cap__isnull=False).first()
    if not hold:
        return
    with transaction.atomic():
        locked = ScreeningRun.objects.select_for_update().get(pk=run.pk)
        snapshot = dict(locked.model_config_snapshot or {})
        snapshot.setdefault('billing_reservation_id', hold.pk)
        locked.model_config_snapshot = snapshot
        locked.save(update_fields=['model_config_snapshot', 'updated_at'])


def claim_run_hold(run, task):
    """Called while the resumable run is locked; no additional funds are taken."""
    hold_id = (run.model_config_snapshot or {}).get('billing_reservation_id')
    if not hold_id:
        return
    hold = CreditReservation.objects.select_for_update().get(pk=hold_id)
    if hold.account.user_id != task.created_by_id or task.created_by_id != run.created_by_id:
        raise ScreeningRunError('screening_budget_owner_conflict', '不能使用其他用户的初筛预占。')
    if hold.status != 'reserved':
        raise ScreeningRunError('screening_budget_closed', '原初筛预占已结束，请重新提交筛选。')
    hold.task = task
    hold.save(update_fields=['task', 'updated_at'])


def finish_task_hold(task, *, preserve_pause=True):
    """Return True when this is a new capped screening hold managed here."""
    if task.task_type != 'ai_screen':
        return False
    hold = CreditReservation.objects.filter(task=task, user_charge_cap__isnull=False,
                                            status='reserved').first()
    if not hold:
        return False
    run = ScreeningRun.objects.filter(pk=(task.config or {}).get('screening_run_id')).first()
    if (preserve_pause and run and run.status == ScreeningRun.Status.STOPPING
            and task.status in ('stopped', 'stopping')):
        return True
    from core.screening.services.screening_run_service import collect_run_usage
    from core.ai import AIUsageContext, AIUsageSettlementService
    from core.services.credit_ledger_service import release_reservation
    usage = collect_run_usage(run) if run else None
    if usage and usage.total_tokens:
        AIUsageSettlementService.settle(AIUsageContext(
            feature='AI筛选', user=run.created_by, project=run.project, task=task,
            model_ids=(run.model_config_snapshot or {}).get('model_ids') or [],
            idempotency_key=f'screening-run:{run.pk}:usage',
        ), usage)
    else:
        release_reservation(hold, status='cancelled', reason='初筛未产生用量，释放整任务预占')
    return True


@transaction.atomic
def settle_project_holds(project):
    """Clear/delete must not erase usage before charging already finished calls."""
    Project.objects.select_for_update().get(pk=project.pk)
    holds = list(CreditReservation.objects.filter(task__project=project,
        task__task_type='ai_screen', user_charge_cap__isnull=False,
        status='reserved').select_related('task').order_by('account_id', 'id'))
    if any(hold.task.status in ('pending', 'queuing', 'running', 'stopping') for hold in holds):
        raise PermissionDenied('初筛仍在执行，请先暂停并等待任务停止后再清除结果或删除项目。')
    for hold in holds:
        finish_task_hold(hold.task, preserve_pause=False)
