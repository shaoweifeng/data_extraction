"""
项目业务服务层

职责：
- 封装项目创建时的阶段/步骤初始化逻辑
- 封装项目删除时的权限校验、文件清理
- 统一项目级权限检查（project.create / project.delete_own）

调用方（project_views.py）只需调用 create_project / delete_project，
不再在 ViewSet 里内联 50+ 行的业务规则。
"""

import logging


from core.models import ActivityLog, Project, ProjectStage, StageStep
from core.workflow.domain.statuses import ProjectStageStatus, StageStepStatus

logger = logging.getLogger(__name__)

# 项目初始化时要创建的阶段列表（顺序即 UI 显示顺序）
PROJECT_STAGE_KEYS = ['SEARCH', 'SCREEN_1', 'SCREEN_2', 'QUALITY', 'EXTRACT', 'META']


# ============================================================================
# 权限检查
# ============================================================================

def _check_permission(user, permission_code: str) -> bool:
    """复用 core.api.common.check_permission 的统一逻辑（role 分级 + 旧 RBAC 兜底）。"""
    from core.api.common import check_permission
    return check_permission(user, permission_code)


# ============================================================================
# 创建项目（含阶段/步骤初始化）
# ============================================================================

def initialize_project(project: Project, user) -> None:
    """
    为新建项目初始化所有阶段和步骤。

    权限校验、配额校验由 ViewSet 的 perform_create 在 serializer.save() 前完成；
    本函数只负责在项目对象已存在后初始化结构。

    Args:
        project: 已保存到 DB 的 Project 对象
        user: 创建用户（保留用于未来 ActivityLog）
    """
    from core.step_config import get_stage_definition

    for stage_key in PROJECT_STAGE_KEYS:
        stage_def = get_stage_definition(stage_key)

        stage = ProjectStage.objects.create(
            project=project,
            stage_key=stage_key,
            name=stage_def.get("name", stage_key),
            order=stage_def.get("order", 100),
            status=ProjectStageStatus.PENDING,
        )

        for step_def in stage_def.get("steps", []):
            StageStep.objects.create(
                stage=stage,
                step_key=step_def["step_key"],
                name=step_def.get("name", step_def["step_key"]),
                order=step_def.get("order", 100),
                can_skip=step_def.get("can_skip", True),
                status=StageStepStatus.PENDING,
            )


def check_create_permission(user) -> None:
    """
    检查用户是否有创建项目的权限和配额。

    Raises:
        PermissionError: 缺少权限或超出配额
    """
    if not _check_permission(user, 'project.create'):
        raise PermissionError("缺少权限：project.create")

    from core.services.entitlement_service import resolve_user_entitlements

    quota = resolve_user_entitlements(user).project_limit
    if quota >= 0:
        current_count = Project.objects.filter(owner=user).count()
        if current_count >= quota:
            raise PermissionError(f"已达当前套餐项目上限({quota}个)")


# ============================================================================
# 删除项目（文件清理 + 数据清理）
# ============================================================================

def check_delete_permission(instance: Project, user) -> None:
    """
    检查用户是否有删除该项目的权限。

    Raises:
        PermissionError: 缺少权限或非项目所有者
    """
    if not _check_permission(user, 'project.delete_own'):
        raise PermissionError("缺少权限：project.delete_own")

    profile = getattr(user, 'profile', None)
    is_platform_admin = user.is_superuser or (profile and profile.role == 'admin')
    if instance.owner != user and not is_platform_admin:
        raise PermissionError("无权删除该项目")


def cleanup_project_files(instance: Project) -> None:
    """
    删除项目关联的所有物理文件和目录。

    清理 data/projects/{id} 整棵子树，在事务提交后执行。
    新业务功能遵循项目目录约定即可自动纳入，无需新增清理分支。
    """
    from django.db import transaction
    from core.storage_layout import remove_project_directory
    project_id = instance.pk
    def cleanup():
        for key in ('media',):
            try:
                remove_project_directory(key, project_id)
            except OSError:
                logger.exception('Project storage cleanup failed project=%s domain=%s', project_id, key)
    transaction.on_commit(cleanup)


def delete_project(instance: Project, user) -> None:
    """
    删除项目的完整流程：权限校验 → 文件清理 → 删除 DB 记录。

    Args:
        instance: 要删除的 Project 对象
        user: 操作用户

    Raises:
        PermissionError: 权限不足
    """
    check_delete_permission(instance, user)
    from django.db import transaction
    from core.research.models import LiteratureSearch, ResearchAICall
    with transaction.atomic():
        # Search admission locks this same project before creating its task/journal.
        # Do not remove the only recovery record while a credit hold is in flight.
        Project.objects.select_for_update().get(pk=instance.pk)
        if (LiteratureSearch.objects.filter(project=instance, status__in=('pending', 'running')).exists()
                or ResearchAICall.objects.filter(project=instance, status__in=('pending', 'running', 'settling')).exists()):
            raise PermissionError('项目仍有检索任务或待结算的 AI 操作，请停止并等待结算完成后再删除。')
        from core.screening.services.reservation_policy import settle_project_holds
        settle_project_holds(instance)
        instance.delete()
