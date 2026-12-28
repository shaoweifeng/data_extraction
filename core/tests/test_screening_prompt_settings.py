"""Admin prompt switches preserve project-level customization and defaults."""

from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, RequestFactory

from core.admin import ScreeningPromptSettingForm
from core.models import Project, ScreeningPromptSetting
from core.rescreening.models import RescreenCorpus, RescreenSettings
from core.rescreening.services.workspace import prompt_configuration, configuration
from core.screening.services.prompt_builder import ScreeningPromptBuilder
from core.screening.services.prompt_configuration import get_prompt
from core.services.screening_prompts import builtin_prompt, default_prompt


class ScreeningPromptSettingTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('prompt-owner')
        self.project = Project.objects.create(name='Prompt project', owner=self.user)
        self.handler = SimpleNamespace(project_obj=self.project, logger=Mock())
        for stage in ('screen', 'rescreen'):
            ScreeningPromptSetting.objects.get_or_create(stage=stage)

    def test_disabled_switch_uses_builtin_and_enabled_switch_preserves_project_priority(self):
        template = 'Global {screening_criteria} {literature_record}'
        setting, _ = ScreeningPromptSetting.objects.update_or_create(
            stage='screen', defaults={'template': template, 'enabled': False})
        self.assertEqual(default_prompt('screen'), builtin_prompt('screen'))
        setting.enabled = True
        setting.full_clean()
        setting.save()
        with patch.object(ScreeningPromptBuilder, '_get_extraction_fields', return_value=[]):
            self.assertEqual(ScreeningPromptBuilder(self.handler)._get_prompt_template(), template)
            self.assertEqual(get_prompt(self.project)['default_prompt'], template)
            self.project.metadata = {'use_custom_prompt': True,
                'custom_prompt': 'Project {screening_criteria} {literature_record}'}
            self.assertEqual(ScreeningPromptBuilder(self.handler)._get_prompt_template(),
                             self.project.metadata['custom_prompt'])
        setting.enabled = False
        setting.save()
        self.assertEqual(default_prompt('screen'), builtin_prompt('screen'))

    def test_rescreen_keeps_supplement_and_version_and_hides_prompt_from_normal_users(self):
        corpus = RescreenCorpus.objects.create(project=self.project)
        RescreenSettings.objects.create(corpus=corpus, version=3, custom_prompt='Project supplement')
        template = builtin_prompt('rescreen') + '\nCheck synonyms.'
        setting, _ = ScreeningPromptSetting.objects.update_or_create(stage='rescreen',
            defaults={'enabled': True, 'template': template})
        setting.full_clean()
        self.assertEqual(prompt_configuration(self.project), ('Project supplement\n\n' + template, 3))
        self.assertNotIn('protocol_prompt', configuration(self.project, self.user))

    def test_admin_validation_and_access(self):
        for stage, template in [('screen', '{screening_criteria}'), ('rescreen', 'Missing protocol')]:
            with self.subTest(stage=stage):
                with self.assertRaises(ValidationError):
                    ScreeningPromptSetting(stage=stage, enabled=True, template=template).full_clean()
        model_admin = admin.site._registry[ScreeningPromptSetting]
        request = RequestFactory().get('/admin/core/screeningpromptsetting/')
        self.user.is_staff = True
        self.user.save()
        request.user = self.user
        self.assertFalse(model_admin.has_change_permission(request))
        self.assertEqual(self.client.get('/admin/core/screeningpromptsetting/').status_code, 302)
        self.user.is_superuser = True
        self.user.save()
        self.assertTrue(model_admin.has_change_permission(request))
        self.client.force_login(self.user)
        setting = ScreeningPromptSetting.objects.get(stage='screen')
        response = self.client.get('/admin/core/screeningpromptsetting/screen/change/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(ScreeningPromptSettingForm(instance=setting).initial['template'], builtin_prompt('screen'))
        template = 'Admin {screening_criteria} {literature_record}'
        response = self.client.post('/admin/core/screeningpromptsetting/screen/change/',
                                   {'enabled': 'on', 'template': template, '_save': 'Save'})
        self.assertEqual(response.status_code, 302)
        setting.refresh_from_db()
        self.assertTrue(setting.enabled)
        self.assertEqual(setting.updated_by_id, self.user.pk)
        self.assertEqual(default_prompt('screen'), template)
        self.assertTrue(admin.models.LogEntry.objects.filter(
            user=self.user, object_id='screen', action_flag=admin.models.CHANGE,
        ).exists())
