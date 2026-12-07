"""Initialize an isolated local workspace; do not modify production accounts."""
from pathlib import Path
import secrets

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from core.models import Project
from core.services.project_service import initialize_project


class Command(BaseCommand):
    help = 'Create a local researcher account and empty research project in the isolated development database.'

    def handle(self, *args, **options):
        if not getattr(settings, 'RESEARCH_LOCAL_EXECUTOR', False):
            raise CommandError('Only available with platform_backend.research_local_settings')
        user, created = get_user_model().objects.get_or_create(username='local-research')
        login_file = Path(settings.BASE_DIR) / 'work' / 'local-login.txt'
        if created:
            password = secrets.token_urlsafe(18)
            user.set_password(password)
            user.save()
            user.profile.role = 'researcher'
            user.profile.save(update_fields=['role'])
            login_file.parent.mkdir(exist_ok=True)
            login_file.write_text(f'用户名: local-research\n密码: {password}\n', encoding='utf-8')
            login_file.chmod(0o600)
        project = Project.objects.filter(owner=user).first()
        if project is None:
            project = Project.objects.create(name='本地 Meta 研究', owner=user)
            initialize_project(project, user)
        self.stdout.write(f'本地研究项目 #{project.pk} 已就绪。登录信息保存在 {login_file}')
