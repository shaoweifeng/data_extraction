from django import forms
from django.conf import settings

from .models import UserProfile


class UserProfileAdminForm(forms.ModelForm):
    """Validate user quotas and concurrency edited through Django Admin."""

    quota_projects = forms.IntegerField(
        label='旧版项目配额',
        min_value=-1,
        help_text='仅兼容旧逻辑；新版实际上限由套餐或“项目配额覆盖”决定。',
    )
    quota_storage_mb_override = forms.IntegerField(
        label='存储配额覆盖(MB)',
        min_value=-1,
        required=False,
        help_text='留空时跟随当前套餐；-1 表示不限。计入索引、PDF、派生文本、导出产物和反馈图片。',
    )

    concurrency_limit = forms.IntegerField(
        label='旧版 AI 筛选并发数',
        help_text='仅供关闭新版套餐开关时兼容旧逻辑；新版请使用“AI 调用槽位覆盖”。',
        min_value=1,
    )
    quota_projects_override = forms.IntegerField(
        label='项目配额覆盖', required=False, min_value=-1,
        help_text='留空时使用当前套餐或免费默认值；-1 表示不限额。',
    )
    ai_call_slots_override = forms.IntegerField(
        label='AI 调用槽位覆盖', required=False, min_value=1,
        help_text='留空时使用当前套餐或免费默认值。该值是用户跨任务共享的总槽位。',
    )

    class Meta:
        model = UserProfile
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        max_concurrency = settings.AI_SCREEN_MAX_GLOBAL_THREADS
        # Django Admin removes readonly fields from the generated form.
        for name in ('concurrency_limit', 'ai_call_slots_override'):
            if name in self.fields:
                self.fields[name].widget.attrs['max'] = max_concurrency

    def clean_concurrency_limit(self):
        value = self.cleaned_data['concurrency_limit']
        max_concurrency = settings.AI_SCREEN_MAX_GLOBAL_THREADS
        if value > max_concurrency:
            raise forms.ValidationError(f'并发数不能超过全局上限 {max_concurrency}')
        return value

    def clean_ai_call_slots_override(self):
        value = self.cleaned_data.get('ai_call_slots_override')
        if value is not None and value > settings.AI_SCREEN_MAX_GLOBAL_THREADS:
            raise forms.ValidationError(
                f'槽位覆盖不能超过全局上限 {settings.AI_SCREEN_MAX_GLOBAL_THREADS}'
            )
        return value
