"""Read-only search audit: original responses and imported snapshots are never edited here."""
from django.contrib import admin
from .models import LiteratureSearch, LiteratureRecord, SearchStrategy, ResearchPromptVersion, ResearchAICall


class SearchAuditAdmin(admin.ModelAdmin):
    actions = None
    list_per_page = 50

    def get_readonly_fields(self, request, obj=None):
        return tuple(field.name for field in self.model._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser and request.path.startswith(('/admin/auth/user/', '/admin/core/project/'))


@admin.register(LiteratureSearch)
class LiteratureSearchAdmin(SearchAuditAdmin):
    list_display = ['id', 'project', 'source', 'status_label', 'total', 'retrieved', 'screening_batch', 'created_at']
    list_filter = ['source', 'status']
    search_fields = ['query', 'project__name']

    @admin.display(description='执行状态', ordering='status')
    def status_label(self, obj):
        return {'pending': '待执行', 'running': '运行中', 'completed': '已完成',
                'partial': '部分完成', 'failed': '失败', 'cancelled': '已停止', 'expired': '已过保留期'}.get(obj.status, obj.status)


@admin.register(LiteratureRecord)
class LiteratureRecordAdmin(SearchAuditAdmin):
    list_display = ['id', 'search', 'identifier', 'title', 'year', 'doi']
    search_fields = ['identifier', 'doi', 'pmid', 'title']


@admin.register(SearchStrategy)
class SearchStrategyAdmin(SearchAuditAdmin):
    list_display = ['id', 'project', 'created_by', 'created_at']


@admin.register(ResearchPromptVersion)
class ResearchPromptVersionAdmin(SearchAuditAdmin):
    list_display = ['id', 'project', 'created_by', 'created_at']


@admin.register(ResearchAICall)
class ResearchAICallAdmin(SearchAuditAdmin):
    list_display = ['id', 'project', 'user', 'action', 'model_id', 'status', 'created_at']
    list_filter = ['status', 'model_id', 'action']
