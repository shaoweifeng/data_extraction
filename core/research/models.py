from django.conf import settings
from django.db import models


class LiteratureSearch(models.Model):
    project = models.ForeignKey('core.Project', on_delete=models.CASCADE, verbose_name='所属项目')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, verbose_name='创建用户')
    source = models.CharField(max_length=20, verbose_name='来源数据库')
    query = models.TextField(verbose_name='检索式')
    limit = models.PositiveIntegerField(default=0, verbose_name='获取数量（0为全部）')
    status = models.CharField(max_length=20, default='pending', verbose_name='执行状态')
    total = models.PositiveIntegerField(default=0, verbose_name='命中数量')
    retrieved = models.PositiveIntegerField(default=0, verbose_name='已获取数量')
    provenance = models.JSONField(default=dict, verbose_name='检索来源与执行记录')
    strategy_snapshot = models.JSONField(default=dict, blank=True, verbose_name='执行时检索策略快照')
    screening_batch = models.ForeignKey('core.ReferenceImportBatch', null=True, blank=True,
        on_delete=models.SET_NULL, related_name='literature_searches', verbose_name='初筛导入批次')
    error = models.TextField(blank=True, verbose_name='错误信息')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='创建时间')
    finished_at = models.DateTimeField(null=True, verbose_name='结束时间')

    def __str__(self):
        return f'文献检索 #{self.pk} · {self.query[:60]}'

    class Meta:
        app_label = 'core'
        db_table = 'plat_literature_search'
        verbose_name = '文献检索任务'
        verbose_name_plural = verbose_name
        indexes = [models.Index(fields=['project', 'status'], name='research_project_status_idx')]


class LiteratureRecord(models.Model):
    search = models.ForeignKey(LiteratureSearch, on_delete=models.CASCADE, related_name='records', verbose_name='所属检索任务')
    identifier = models.CharField(max_length=100, verbose_name='来源记录标识')
    title = models.TextField(verbose_name='文献标题')
    abstract = models.TextField(blank=True, verbose_name='摘要')
    doi = models.CharField(max_length=255, blank=True, verbose_name='DOI')
    pmid = models.CharField(max_length=64, blank=True, verbose_name='PMID')
    year = models.CharField(max_length=20, blank=True, verbose_name='出版年份')
    authors = models.JSONField(default=list, verbose_name='作者')
    journal = models.TextField(blank=True, verbose_name='期刊或书名')
    raw = models.JSONField(default=dict, verbose_name='完整原始响应')
    bibliography = models.JSONField(default=dict, blank=True, verbose_name='标准书目字段')
    field_status = models.JSONField(default=dict, blank=True, verbose_name='字段来源状态')
    metadata_version = models.PositiveSmallIntegerField(default=0, verbose_name='元信息映射版本')
    raw_sha256 = models.CharField(max_length=64, blank=True, default='', verbose_name='原始响应哈希')

    def __str__(self):
        return f'检索题录 #{self.pk} · {self.title[:60]}'

    class Meta:
        app_label = 'core'
        db_table = 'plat_literature_record'
        verbose_name = '文献检索题录'
        verbose_name_plural = verbose_name
        constraints = [models.UniqueConstraint(fields=['search', 'identifier'], name='research_search_record_unique')]


class SearchStrategy(models.Model):
    project = models.ForeignKey('core.Project', on_delete=models.CASCADE, verbose_name='所属项目')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, verbose_name='创建用户')
    snapshot = models.JSONField(default=dict, verbose_name='策略快照')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='创建时间')

    def __str__(self):
        return f'检索策略 #{self.pk}'

    class Meta:
        app_label = 'core'
        db_table = 'plat_search_strategy'
        verbose_name = '文献检索策略'
        verbose_name_plural = verbose_name


class ResearchPromptVersion(models.Model):
    project = models.ForeignKey('core.Project', on_delete=models.CASCADE, verbose_name='所属项目')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, verbose_name='创建用户')
    config = models.JSONField(default=dict, verbose_name='提示词配置')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='创建时间')

    def __str__(self):
        return f'检索提示词版本 #{self.pk}'

    class Meta:
        app_label = 'core'
        db_table = 'plat_research_prompt_version'
        verbose_name = '检索提示词版本'
        verbose_name_plural = verbose_name
