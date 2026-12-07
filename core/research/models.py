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
        constraints = [models.UniqueConstraint(fields=['search', 'identifier'], name='research_search_record_unique')]


class ExtractedEffect(models.Model):
    project = models.ForeignKey('core.Project', on_delete=models.CASCADE)
    study_id = models.CharField(max_length=200)
    cohort_id = models.CharField(max_length=200)
    outcome = models.CharField(max_length=200)
    timepoint = models.CharField(max_length=100)
    contrast = models.CharField(max_length=200)
    adjustment = models.CharField(max_length=100, default='unadjusted')
    effect_type = models.CharField(max_length=10)
    data = models.JSONField(default=dict)
    source = models.JSONField(default=dict)
    status = models.CharField(max_length=20, default='draft')
    version = models.PositiveIntegerField(default=1)
    history = models.JSONField(default=list)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = 'core'


class MetaAnalysisRun(models.Model):
    project = models.ForeignKey('core.Project', on_delete=models.CASCADE)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    status = models.CharField(max_length=20, default='pending')
    config = models.JSONField(default=dict)
    input_snapshot = models.JSONField(default=list)
    input_sha256 = models.CharField(max_length=64)
    result = models.JSONField(default=dict)
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        app_label = 'core'


class SearchStrategy(models.Model):
    project = models.ForeignKey('core.Project', on_delete=models.CASCADE)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    snapshot = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'core'


class ResearchPromptVersion(models.Model):
    project = models.ForeignKey('core.Project', on_delete=models.CASCADE)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    config = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'core'
