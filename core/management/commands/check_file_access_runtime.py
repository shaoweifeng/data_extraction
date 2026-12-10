"""Read-only application-side checks; cannot certify a remote reverse proxy."""
import json

from django.core.management.base import BaseCommand, CommandError
from django.urls import resolve


class Command(BaseCommand):
    help = '只读检查文件鉴权路由和静态目录边界；不连接业务数据库或探测线上 Nginx。'

    def add_arguments(self, parser):
        parser.add_argument('--json', action='store_true')

    def handle(self, **options):
        from core.api.legacy_media_views import legacy_media, blocked_private_path
        checks = []
        for path, expected in [('/media/__probe__', legacy_media),
                ('/private_media/__probe__', blocked_private_path),
                ('/data/__probe__', blocked_private_path),
                ('/workspaces/__probe__', blocked_private_path)]:
            checks.append({'check': path, 'ok': resolve(path).func is expected})
        from core.storage_layout import validate_storage_roots
        for problem in validate_storage_roots():
            checks.append({'check': 'storage_root_boundary', 'error': problem, 'ok': False})
        ok = all(row['ok'] for row in checks)
        report = {'application_ok': ok, 'checks': checks,
            'nginx': 'unverified', 'database_accessed': False,
            'next': '线上另行核对 nginx -T 并执行未登录/跨项目下载验证；此命令不证明反向代理无静态旁路。'}
        self.stdout.write(json.dumps(report, ensure_ascii=False) if options['json'] else
            ('应用侧文件访问检查通过' if ok else '应用侧文件访问检查失败') + '\n' + report['next'])
        if not ok:
            raise CommandError('文件路由或静态目录配置存在不安全边界。')
