"""Public catalog and DB-authorized playback; draft previews require platform admin."""
import mimetypes
import re
from pathlib import Path
from urllib.parse import quote

from django.conf import settings
from django.db.models import Q, Count
from django.http import Http404, HttpResponse, FileResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils.http import content_disposition_header
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from core.services.access_policy import ProjectAccessPolicy
from core.services.file_response import storage_file_name
from .models import Tutorial, TutorialCategory


def is_editor(user):
    return bool(user.is_authenticated and user.is_active and user.is_staff
                and ProjectAccessPolicy.is_platform_admin(user))


def item_data(item):
    return {'id': item.pk, 'title': item.title, 'description': item.description,
            'category_id': item.category_id, 'category': item.category.name,
            'feature': item.feature,
            'video_url': reverse('tutorial-file', args=[item.pk, 'video']),
            'cover_url': reverse('tutorial-file', args=[item.pk, 'cover']) if item.cover else '',
            'published': item.published}


@api_view(['GET'])
@permission_classes([AllowAny])
def catalog(request):
    items = Tutorial.objects.filter(published=True).select_related('category')
    category = request.query_params.get('category', '')
    feature = request.query_params.get('feature', '')
    query = request.query_params.get('q', '').strip()[:160]
    if category:
        if not category.isdecimal():
            return Response({'error': '分类参数无效。'}, status=400)
        items = items.filter(category_id=category)
    if feature:
        items = items.filter(feature=feature)
    if query:
        items = items.filter(Q(title__icontains=query) | Q(description__icontains=query))
    try:
        page = max(1, int(request.query_params.get('page', 1)))
    except (ValueError, TypeError):
        return Response({'error': '页码无效。'}, status=400)
    total = items.count()
    page = min(page, max(1, (total + 11) // 12))
    # Aggregate queries do not preserve Meta.ordering on every database backend.
    categories = TutorialCategory.objects.annotate(
        count=Count('tutorial', filter=Q(tutorial__published=True)),
    ).order_by('order', 'id')
    return Response({'items': [item_data(i) for i in items[(page - 1) * 12:page * 12]],
                     'total': total, 'page': page, 'page_size': 12,
                     'categories': list(categories.values('id', 'name', 'count'))})


@api_view(['GET'])
@permission_classes([AllowAny])
def detail(request, pk):
    items = Tutorial.objects.select_related('category')
    if not is_editor(request.user):
        items = items.filter(published=True)
    return Response(item_data(get_object_or_404(items, pk=pk)))


@api_view(['GET', 'HEAD'])
@permission_classes([AllowAny])
def media(request, pk, kind):
    items = Tutorial.objects.all()
    if not is_editor(request.user):
        items = items.filter(published=True)
    row = get_object_or_404(items, pk=pk)
    if kind not in ('video', 'cover'):
        raise Http404
    field = getattr(row, kind)
    name = storage_file_name(field)
    if not re.fullmatch(r'(videos|covers)/[a-f0-9]{32}\.(mp4|jpg|jpeg|png|webp)', name):
        raise Http404
    try:
        size = field.storage.size(name)
    except OSError:
        raise Http404 from None
    content_type = 'video/mp4' if kind == 'video' else mimetypes.guess_type(name)[0]
    headers = {'Accept-Ranges': 'bytes', 'X-Content-Type-Options': 'nosniff',
               'Cache-Control': 'private, no-store',
               'Content-Disposition': content_disposition_header(False, Path(name).name)}
    if settings.TUTORIAL_NGINX_ACCEL:
        # Nginx's internal location handles ranges; drafts still pass this authorization.
        headers['X-Accel-Redirect'] = '/_tutorial_files/' + quote(name, safe='/')
        return HttpResponse(content_type=content_type, headers=headers)
    start, end = 0, size - 1
    ranged = bool(request.headers.get('Range'))
    if ranged:
        raw = request.headers['Range']
        match = re.fullmatch(r'bytes=(\d*)-(\d*)', raw) if len(raw) < 100 else None
        if match and any(match.groups()):
            first, last = match.groups()
            if first:
                start, end = int(first), min(int(last), size - 1) if last else size - 1
            else:
                start = max(0, size - int(last))
        else:
            start = size
        if not 0 <= start <= end < size:
            return HttpResponse(status=416, content_type=content_type,
                                headers={**headers, 'Content-Range': f'bytes */{size}'})
        headers['Content-Range'] = f'bytes {start}-{end}/{size}'
    headers['Content-Length'] = str(end - start + 1)
    if request.method == 'HEAD':
        return HttpResponse(status=206 if ranged else 200, content_type=content_type, headers=headers)
    try:
        handle = field.storage.open(name, 'rb')
    except OSError:
        raise Http404 from None
    if not ranged:
        return FileResponse(handle, content_type=content_type, headers=headers)
    handle.seek(start)

    def chunks():
        remaining = end - start + 1
        try:
            while remaining:
                chunk = handle.read(min(64 * 1024, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk
        finally:
            handle.close()
    response = StreamingHttpResponse(chunks(), status=206, content_type=content_type, headers=headers)
    response._resource_closers.append(handle.close)
    return response
