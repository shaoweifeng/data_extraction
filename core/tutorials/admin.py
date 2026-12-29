from types import SimpleNamespace
from django import forms
from django.contrib import admin
from django.contrib.admin.widgets import AdminFileWidget
from django.urls import reverse
from django.utils.html import format_html
from core.tutorials.views import is_editor
from .models import Tutorial, TutorialCategory


class TutorialFileWidget(AdminFileWidget):
    def render(self, name, value, attrs=None, renderer=None):
        # Retain Django's replace/clear UI, but link through DB-authorized endpoints.
        if value and getattr(value, 'name', '') and getattr(value, 'instance', None) and value.instance.pk:
            value = SimpleNamespace(name=value.name, url=reverse('tutorial-file', args=[value.instance.pk, name]))
        return super().render(name, value, attrs, renderer)


class TutorialForm(forms.ModelForm):
    class Meta:
        model = Tutorial
        fields = '__all__'
        widgets = {'video': TutorialFileWidget, 'cover': TutorialFileWidget,
                   'description': forms.Textarea(attrs={'rows': 3, 'cols': 70})}

    def clean_video(self):
        value = self.cleaned_data.get('video')
        if not value and self.instance.pk:
            return self.instance.video
        return value


class PlatformContentAdmin(admin.ModelAdmin):
    def has_module_permission(self, request):
        return is_editor(request.user)

    def has_view_permission(self, request, obj=None):
        return is_editor(request.user)

    has_add_permission = has_view_permission
    has_change_permission = has_view_permission
    has_delete_permission = has_view_permission


@admin.register(TutorialCategory)
class TutorialCategoryAdmin(PlatformContentAdmin):
    list_display = ['name', 'order']
    ordering = ['order', 'id']


@admin.register(Tutorial)
class TutorialAdmin(PlatformContentAdmin):
    form = TutorialForm
    list_display = ['title', 'category', 'feature', 'published', 'order', 'updated_at', 'preview']
    list_filter = ['published', 'category', 'feature']
    search_fields = ['title', 'description']
    readonly_fields = ['preview', 'created_at', 'updated_at', 'current_files']
    fields = ['title', 'category', 'description', 'feature', 'video', 'cover', 'current_files',
              'order', 'published', 'preview', 'created_at', 'updated_at']
    # No bulk publish action: each publication must pass the model's file validation.
    actions = None

    @admin.display(description='预览')
    def preview(self, obj):
        if not obj or not obj.pk:
            return '保存草稿后可预览。'
        return format_html('<a href="/tutorials?preview={}" target="_blank" rel="noopener">预览教程 ↗</a>', obj.pk)

    @admin.display(description='当前文件')
    def current_files(self, obj):
        if not obj or not obj.pk:
            return '尚未上传'
        cover = reverse('tutorial-file', args=[obj.pk, 'cover']) if obj.cover else ''
        return format_html('<a href="{}" target="_blank" rel="noopener">查看视频</a> · {}',
                           reverse('tutorial-file', args=[obj.pk, 'video']),
                           format_html('<a href="{}" target="_blank" rel="noopener">查看封面</a>', cover) if cover else '默认封面')

    class Media:
        js = ['core/tutorials/upload.js']
        css = {'all': ['core/tutorials/upload.css']}
