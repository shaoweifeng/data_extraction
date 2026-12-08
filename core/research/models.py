from django.conf import settings
from django.db import models


class LiteratureSearch(models.Model):
    project = models.ForeignKey('core.Project', on_delete=models.CASCADE)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    source = models.CharField(max_length=20)
    query = models.TextField()
    limit = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=20, default='pending')
    total = models.PositiveIntegerField(default=0)
    retrieved = models.PositiveIntegerField(default=0)
    provenance = models.JSONField(default=dict)
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        app_label = 'core'
        db_table = 'plat_literature_search'
        verbose_name = '文献检索任务'
        verbose_name_plural = verbose_name


class LiteratureRecord(models.Model):
    search = models.ForeignKey(LiteratureSearch, on_delete=models.CASCADE, related_name='records')
    identifier = models.CharField(max_length=100)
    title = models.TextField()
    abstract = models.TextField(blank=True)
    doi = models.CharField(max_length=255, blank=True)
    pmid = models.CharField(max_length=64, blank=True)
    year = models.CharField(max_length=20, blank=True)
    authors = models.JSONField(default=list)
    journal = models.TextField(blank=True)
    raw = models.JSONField(default=dict)

    class Meta:
        app_label = 'core'
        db_table = 'plat_literature_record'
        verbose_name = '文献检索题录'
        verbose_name_plural = verbose_name
        constraints = [models.UniqueConstraint(fields=['search', 'identifier'], name='research_search_record_unique')]


class SearchStrategy(models.Model):
    project = models.ForeignKey('core.Project', on_delete=models.CASCADE)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    snapshot = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'core'
        db_table = 'plat_search_strategy'
        verbose_name = '文献检索策略'
        verbose_name_plural = verbose_name


class ResearchPromptVersion(models.Model):
    project = models.ForeignKey('core.Project', on_delete=models.CASCADE)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    config = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'core'
        db_table = 'plat_research_prompt_version'
        verbose_name = '检索提示词版本'
        verbose_name_plural = verbose_name
