"""Read-only search deployment checks; no provider calls, repairs or task dispatch."""
import json
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.migrations.recorder import MigrationRecorder
from core.ai.providers import provider_is_configured
from core.models_billing import ModelBillingRate
from core.research.limits import budget
from core.research.models import SearchResourceLock
from core.services.ai_models_config import get_model_config
from core.services import concurrency_service

REQUIRED_TASKS = {'core.research.tasks.search_task', 'core.research.tasks.maintain_searches',
                  'core.executors.celery_tasks.execute_async_step'}


def check_search_runtime(*, workers=False):
    checks = []
    def add(name, passed, detail):
        checks.append({'name':name, 'ok':bool(passed), 'detail':detail})
    try:
        applied = MigrationRecorder.Migration.objects.filter(app='core',name='0064_search_task_execution').exists()
        add('schema', applied and SearchResourceLock.objects.filter(key='storage').exists(),
            '需要 core 0064 迁移及检索存储计数器；本命令不执行迁移。')
    except Exception:
        add('schema',False,'数据库不可用或检索迁移尚未完成。')
    flags = ('MODEL_WEIGHTED_BILLING_ENABLED','CREDIT_BATCH_LEDGER_ENABLED','BILLING_RESERVATION_ENABLED')
    add('billing',all(getattr(settings,key,False) for key in flags),' / '.join(flags))
    model = get_model_config(settings.LITERATURE_SEARCH_AI_MODEL_ID)
    add('ai_model', bool(model) and provider_is_configured(model['id']), '默认检索 AI 模型须有效且已配置；不发起模型调用。')
    try:
        statuses = ['published'] + (['draft'] if settings.MODEL_WEIGHTED_BILLING_ALLOW_DRAFT else [])
        rates = bool(model) and ModelBillingRate.objects.filter(version=settings.MODEL_WEIGHTED_BILLING_PRICING_VERSION,
            status__in=statuses,model_id=model['id']).exists()
        add('rates',rates,'当前计费版本须包含默认检索模型费率。')
    except Exception:
        add('rates',False,'费率表暂不可读或尚未迁移。')
    client = None
    try:
        client = concurrency_service._get_redis()
        add('redis',client.ping(),'检索限速与 AI 共享槽位所需 Redis。')
    except Exception:
        add('redis',False,'Redis 不可达；并发与上游限流会拒绝新请求。')
    finally:
        if client is not None: client.close()
    schedule = settings.CELERY_BEAT_SCHEDULE.get('recover-literature-search-minute',{})
    add('beat_schedule',schedule.get('task')=='core.research.tasks.maintain_searches' and schedule.get('schedule')==60,
        '每分钟维护任务配置；仍须单独运行一个 Beat 进程。')
    if workers:
        try:
            from platform_backend.celery import app
            # Do not occupy the shared broker pool while inspect tries to publish its own message.
            with app.connection_for_read(connect_timeout=3, transport_options={
                    'socket_connect_timeout':3, 'socket_timeout':3, 'max_retries':0}) as connection:
                connection.ensure_connection(max_retries=0)
                replies = app.control.inspect(connection=connection, timeout=3).registered() or {}
            missing = {worker:sorted(REQUIRED_TASKS-set(tasks)) for worker,tasks in replies.items()
                       if REQUIRED_TASKS-set(tasks)}
            add('workers',bool(replies) and not missing,
                '全部响应 Worker 已注册检索/维护/步骤任务。' if replies and not missing else 'Worker 未响应或未注册完整任务，请重启所有 Worker。')
        except Exception:
            add('workers',False,'无法检查 Worker 注册；请确认 Worker 与 Redis。')
    return {'ok':all(row['ok'] for row in checks),'checks':checks,'limits':budget(),
            'worker_check_requested':workers,'provider_called':False}


class Command(BaseCommand):
    help = '只读检查文献检索迁移、计费、默认模型、Redis 与 Beat；不调用模型或创建任务'
    def add_arguments(self,parser):
        parser.add_argument('--json',action='store_true',dest='as_json')
        parser.add_argument('--workers',action='store_true',help='同时通过 Celery inspect 检查在线 Worker 注册')
    def handle(self,*args,**options):
        result = check_search_runtime(workers=options['workers'])
        if options['as_json']:
            self.stdout.write(json.dumps(result,ensure_ascii=False,indent=2))
        else:
            for row in result['checks']:
                self.stdout.write(f"{'通过' if row['ok'] else '未通过'} · {row['name']} · {row['detail']}")
        if not result['ok']:
            raise CommandError('文献检索部署检查未全部通过；未修改配置、数据或任务。')
