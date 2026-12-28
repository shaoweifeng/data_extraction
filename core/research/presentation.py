"""Project/topic-local display numbers; persisted IDs and provenance remain immutable."""
from django.db.models import Case, When, CharField, Count, Max, F, OuterRef, Q, Subquery, Value
from django.db.models.fields.json import KeyTextTransform, KeyTransform
from django.db.models.functions import Cast, Coalesce, Concat, Trim

from .models import LiteratureSearch, SearchStrategy


def searches_for(project):
    def base():
        return LiteratureSearch.objects.filter(project=project).annotate(topic_name=Trim(Coalesce(
            KeyTextTransform('topic', 'strategy_snapshot'),
            KeyTextTransform('topic', KeyTransform('snapshot', 'strategy_snapshot')),
            Value(''), output_field=CharField()))).annotate(topic_key=Coalesce(
            KeyTextTransform('topic_id', 'strategy_snapshot'),
            Case(When(strategy_snapshot__strategy_id__isnull=True, then=Concat(Value('manual:'), F('topic_name'))), default=Concat(Value('legacy:'), KeyTextTransform('strategy_id', 'strategy_snapshot')), output_field=CharField()),
            Value(''), output_field=CharField()))
    earlier = base().filter(topic_key=OuterRef('topic_key'), pk__lte=OuterRef('pk')).order_by().values('project_id').annotate(n=Count('pk')).values('n')
    return base().annotate(display_number=Subquery(earlier))


def full_runs(rows):
    return rows.filter(Q(provenance__purpose__isnull=True) | ~Q(provenance__purpose='preview'))


def strategy_versions(project, *, topics=False, topic_id=None, before=None, size=30, version_id=None):
    def base():
        return SearchStrategy.objects.filter(project=project).annotate(topic_name=Trim(Coalesce(
            KeyTextTransform('topic', 'snapshot'), Value(''), output_field=CharField()))).annotate(topic_key=Coalesce(
            KeyTextTransform('topic_id', 'snapshot'), Concat(Value('legacy:'), Cast(F('pk'), CharField())), output_field=CharField()))
    earlier = base().filter(topic_key=OuterRef('topic_key'), pk__lte=OuterRef('pk')).order_by().values('project_id').annotate(n=Count('pk')).values('n')
    project_earlier = SearchStrategy.objects.filter(project=project, pk__lte=OuterRef('pk')).order_by().values('project_id').annotate(n=Count('pk')).values('n')
    visible = base().filter(Q(snapshot__history_deleted__isnull=True) | ~Q(snapshot__history_deleted=True))
    if topics:
        # Select heads before applying the cursor so a topic never reappears.
        heads = visible.order_by().values('topic_key').annotate(latest=Max('pk')).values('latest')
        visible = visible.filter(pk__in=Subquery(heads))
    elif topic_id:
        visible = visible.filter(topic_key=topic_id)
    if before:
        visible = visible.filter(pk__lt=before)
    if version_id:
        visible = visible.filter(pk=version_id)
    rows = list(visible.annotate(display_number=Subquery(earlier),
        history_number=Subquery(project_earlier)).order_by('-pk')[:size])
    # Prefer the latest full acquisition over its preview; retries are never summed.
    records = {}
    for search in LiteratureSearch.objects.filter(project=project,
            strategy_snapshot__strategy_id__in=[row.pk for row in rows]).only(
                'id', 'strategy_snapshot', 'provenance', 'retrieved', 'total', 'status').order_by('-pk').iterator():
        key = search.strategy_snapshot.get('strategy_id')
        preview = search.provenance.get('purpose') == 'preview'
        if key not in records or (records[key]['preview'] and not preview):
            records[key] = {'retrieved': search.retrieved, 'total': search.total,
                            'status': search.status, 'preview': preview}
    return [{'id': row.pk, 'display_number': row.display_number, 'history_number': row.history_number, 'snapshot': {**row.snapshot, 'topic_id': row.topic_key},
             'created_at': row.created_at, 'records': records.get(row.pk)} for row in rows]
