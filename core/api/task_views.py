from rest_framework import serializers as drf_serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from ..models import Task
from ..serializers import TaskSerializer
from ..services.file_access import FileAccessPolicy
from ..services.file_response import private_cache_headers
from ..workflow.domain.statuses import TaskStatus


class TaskViewSet(viewsets.ModelViewSet):
    serializer_class = TaskSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        queryset = FileAccessPolicy.project_resources(Task.objects.all(), self.request.user)

        project_id = self.request.query_params.get('project')
        if project_id:
            queryset = queryset.filter(project_id=project_id)

        return queryset

    def perform_create(self, serializer):
        from ..services import start_task

        user = self.request.user
        task_type = serializer.validated_data.get('task_type', '')
        config = serializer.validated_data.get('config', {})
        project = serializer.validated_data.get('project')

        if not project:
            raise drf_serializers.ValidationError("缺少项目ID")

        try:
            task = start_task(project.id, task_type, config, user)
            serializer.instance = task
        except PermissionError as e:
            raise drf_serializers.ValidationError(str(e))
        except ValueError as e:
            raise drf_serializers.ValidationError(str(e))
        except Exception as e:
            raise drf_serializers.ValidationError(f"启动失败: {str(e)}")

    def perform_update(self, serializer):
        if serializer.instance.task_type == 'ai_screen' or serializer.validated_data.get('task_type') == 'ai_screen':
            raise drf_serializers.ValidationError('初筛任务的配置和计费快照不能直接修改，请使用筛选或续筛操作。')
        if serializer.instance.task_type in ('literature_search', 'search_ai') or serializer.validated_data.get('task_type') in ('literature_search', 'search_ai'):
            raise drf_serializers.ValidationError('检索任务与计费记录只能通过专用接口操作。')
        serializer.save()

    def perform_destroy(self, instance):
        if instance.task_type in ('literature_search', 'search_ai'):
            raise drf_serializers.ValidationError('检索任务包含来源或计费审计记录，不能直接删除。')
        if instance.task_type == 'ai_screen':
            from django.db import transaction
            from core.models_billing import CreditReservation
            from core.screening.services.reservation_policy import finish_task_hold
            with transaction.atomic():
                locked = Task.objects.select_for_update().get(pk=instance.pk)
                protected = CreditReservation.objects.filter(task=locked,
                    user_charge_cap__isnull=False, status='reserved').exists()
                if protected and locked.status in ('pending', 'queuing', 'running', 'stopping'):
                    raise drf_serializers.ValidationError('初筛仍在执行，请先暂停并等待停止后再删除。')
                finish_task_hold(locked, preserve_pause=False)
                locked.delete()
            return
        instance.delete()

    @action(detail=True, methods=['post'])
    def stop(self, request, pk=None):
        from ..services import stop_task

        task = self.get_object()

        if task.status not in (TaskStatus.QUEUING, TaskStatus.RUNNING, TaskStatus.PENDING):
            return Response({"error": "任务未在运行"}, status=status.HTTP_400_BAD_REQUEST)

        success = stop_task(task, request.user)

        if success:
            return Response({"message": "任务已停止"})

        return Response({"error": "停止失败"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['post'])
    def resume(self, request, pk=None):
        from ..services import resume_task

        task = self.get_object()
        if task.task_type in ('literature_search', 'search_ai'):
            return Response({'error': '请在文献检索页面重新检索或重试 AI 辅助。'}, status=400)

        if task.status != TaskStatus.STOPPED:
            return Response({"error": "只能恢复已停止的任务"}, status=status.HTTP_400_BAD_REQUEST)

        try:
            new_task = resume_task(task, request.user)
            return Response({"message": "任务已恢复", "task": TaskSerializer(new_task).data})
        except Exception as e:
            return Response({"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['get'])
    def logs(self, request, pk=None):
        from ..services import read_task_logs

        task = self.get_object()
        return private_cache_headers(Response(read_task_logs(task.id, last_n=200)))

    @action(detail=True, methods=['get'])
    def tail(self, request, pk=None):
        from ..services import tail_task_logs

        task = self.get_object()
        last_n = int(request.query_params.get('n', 50))
        lines = tail_task_logs(task.id, last_n=last_n)

        return private_cache_headers(Response({"lines": lines, "log_content": '\n'.join(lines) if lines else '暂无日志'}))
