"""Read-only compatibility for old media URLs, backed by authorized DB records."""
import mimetypes

from django.http import Http404
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from core.api.common import check_permission
from core.models import DataFile
from core.services.file_access import FileAccessPolicy
from core.services.file_links import valid_legacy_name
from core.services.file_response import private_file_response, INLINE_CONTENT_TYPES


@api_view(['GET', 'HEAD'])
@permission_classes([IsAuthenticated])
def legacy_media(request, path):
    # Django has decoded the URL once. Never unquote twice or join this to MEDIA_ROOT.
    if not valid_legacy_name(path):
        raise Http404
    if not check_permission(request.user, 'file.download'):
        return Response({'error': '缺少权限：file.download'}, status=403)
    row = FileAccessPolicy.project_resources(DataFile.objects.all(), request.user).filter(file=path).first()
    if row is None:
        raise Http404
    content_type = mimetypes.guess_type(row.filename)[0] or 'application/octet-stream'
    return private_file_response(request, row.file, filename=row.filename,
        content_type=content_type, as_attachment=content_type not in INLINE_CONTENT_TYPES,
        allow_ranges=content_type == 'application/pdf')


def blocked_private_path(request, path=''):
    raise Http404
