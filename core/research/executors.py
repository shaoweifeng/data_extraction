"""Search handlers use the platform executor, workspace, reporter and delivery lifecycle."""
from core.executors.registry import register
from core.executors.step_handler import BaseStepHandler, TaskAwaitingSettlement, TaskQueueWait
from .errors import ResearchError


@register('literature_search')
class LiteratureSearchHandler(BaseStepHandler):
    execution_mode = 'async'

    def execute(self):
        from .runtime import claim_search
        from .search import run_search
        run, acquired = claim_search(self.task_obj.config['literature_search_id'])
        if acquired is None:
            from .limits import budget
            limits = run.limits_snapshot or budget()
            raise TaskQueueWait('检索执行容量已满，等待公共任务队列再次派发。',
                max_retries=limits['queue_seconds']//5+1)
        if acquired:
            self.logger.info(f'[检索] 数据库={run.source}，运行 #{run.pk}')
            run_search(run, reporter=self.logger)
        run.refresh_from_db()
        if run.status == 'completed':
            self.logger.info(f'[检索完成] 已保存 {run.retrieved} 条，数据库命中 {run.total} 条。')
            return True
        if run.status == 'cancelled':
            self.logger.warning(run.error or '检索已停止，已获取题录保留。')
            return False
        raise ResearchError(run.error or '检索未完成，已获取题录保留。')


@register('search_ai')
class SearchAIHandler(BaseStepHandler):
    execution_mode = 'async'

    def execute(self):
        from .ai import run_ai_task
        labels = {'suggest': '主题拆解', 'suggest-group': '概念扩展', 'annotate': '术语注释',
            'translate-terms': '术语翻译', 'prompt-test': '提示词测试'}
        action = self.task_obj.config.get('action', '')
        self.logger.info(f"[AI辅助] {labels.get(action, action)}；模型={','.join(self.task_obj.config.get('model_ids', []))}。使用提交时冻结的配置与费率。")
        try:
            result = run_ai_task(self.task_obj.pk)
        except ResearchError as exc:
            if exc.code == 'search_settlement_pending':
                raise TaskAwaitingSettlement(str(exc)) from exc
            raise
        self.logger.info(f"[AI辅助完成] 本次消耗 {result.get('billing', {}).get('credits_consumed', 0)} 积分。")
        return True
