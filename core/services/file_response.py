"""Private Storage-backed file responses, independent of any feature's models.

Callers must first authorize the owning resource. Only a persisted FieldFile is
accepted; request-supplied absolute paths and URLs are not an input mechanism.
"""
import re
from pathlib import Path, PurePosixPath

from django.core.exceptions import SuspiciousFileOperation
from django.http import FileResponse, Http404, HttpResponse, StreamingHttpResponse
from django.utils.http import content_disposition_header


INLINE_CONTENT_TYPES = frozenset({
    'application/pdf', 'image/png', 'image/jpeg', 'image/webp', 'image/gif',
})


def safe_download_name(filename):
    name = str(filename or '').replace('\\', '/').rsplit('/', 1)[-1]
    name = re.sub(r'[\x00-\x1f\x7f]', '', name).strip()
    return name[:255] if name not in ('', '.', '..') else 'download'


def storage_file_name(field_file):
    """Validate persisted names too: a bad DB value must not escape its Storage."""
    name = getattr(field_file, 'name', '')
    if (not isinstance(name, str) or not name or '\\' in name or '\x00' in name
            or PurePosixPath(name).is_absolute() or re.match(r'^[a-zA-Z]:', name)
            or any(part in ('.', '..') for part in name.split('/'))):
        raise Http404('文件不存在。')
    storage = field_file.storage
    instance = getattr(field_file, 'instance', None)
    if instance is not None:
        # Sharing a root must not turn a corrupt cross-project/file-domain DB key
        # into authorized bytes from another resource's subtree.
        try:
            if hasattr(storage, 'resource_prefix'):
                prefix = storage.resource_prefix(instance)
            elif getattr(instance, 'project_id', None) is not None:
                from core.storage_layout import project_prefix
                prefix = project_prefix(instance.project_id) + '/'
            else:
                prefix = None
            if prefix is not None and not name.startswith(prefix):
                raise Http404('文件不存在。')
        except (AttributeError, ValueError, TypeError):
            raise Http404('文件不存在。') from None
    try:
        local_path = storage.path(name)
    except (AttributeError, NotImplementedError):
        # Object storage has keys, not local filesystem paths.
        return name
    try:
        if hasattr(storage, 'resource_prefix'):
            from core.storage_layout import storage_path_is_safe
            if not storage_path_is_safe(local_path):
                raise Http404('文件不存在。')
        root = Path(storage.location).resolve()
        path = Path(local_path).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise Http404('文件不存在。')
    except (OSError, ValueError, RuntimeError, SuspiciousFileOperation):
        raise Http404('文件不存在。') from None
    return name


def private_cache_headers(response):
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


def private_response_headers(response, *, filename, as_attachment=True,
                             content_type='application/octet-stream'):
    """Also usable for authorized, on-the-fly exports without a stored file."""
    if not as_attachment and content_type not in INLINE_CONTENT_TYPES:
        as_attachment, content_type = True, 'application/octet-stream'
    response['Content-Type'] = content_type
    response['Content-Disposition'] = content_disposition_header(
        as_attachment, safe_download_name(filename),
    )
    private_cache_headers(response)
    # Keep native PDF rendering intact; image/attachment responses cannot execute HTML.
    if content_type != 'application/pdf':
        response['Content-Security-Policy'] = "default-src 'none'; sandbox"
    return response


def private_file_response(request, field_file, *, filename=None,
                          content_type='application/octet-stream', as_attachment=True,
                          allow_ranges=False, sha256=''):
    """Stream a private file; support HEAD and bounded single byte ranges for PDFs.

    Missing/unsafe storage values consistently raise Http404. Feature adapters
    may translate that into their existing JSON envelope or expired-export 410.
    """
    handle = None
    try:
        name = storage_file_name(field_file)
        storage = field_file.storage
        size = storage.size(name)
        handle = storage.open(name, 'rb')
    except (OSError, ValueError, SuspiciousFileOperation):
        if handle is not None:
            handle.close()
        raise Http404('文件不存在。') from None

    headers = {}
    if allow_ranges:
        headers['Accept-Ranges'] = 'bytes'
    if re.fullmatch(r'[0-9a-fA-F]{64}', sha256 or ''):
        headers['ETag'] = f'"{sha256}"'
    range_header = request.headers.get('Range', '') if allow_ranges else ''
    if range_header and request.headers.get('If-Range') not in (None, headers.get('ETag')):
        range_header = ''
    if range_header:
        match = re.fullmatch(r'bytes=(\d*)-(\d*)', range_header) if len(range_header) <= 100 else None
        start, end = 0, size - 1
        if match and any(match.groups()):
            first, last = match.groups()
            if first:
                start, end = int(first), min(int(last), size - 1) if last else size - 1
            else:
                start = max(0, size - int(last))
        else:
            start, end = size, -1
        if not 0 <= start <= end < size:
            handle.close()
            response = HttpResponse(status=416, headers={**headers, 'Content-Range': f'bytes */{size}'})
            return private_response_headers(response, filename=filename or name,
                as_attachment=as_attachment, content_type=content_type)
        headers.update({'Content-Range': f'bytes {start}-{end}/{size}',
                        'Content-Length': str(end - start + 1)})
        if request.method == 'HEAD':
            handle.close()
            response = HttpResponse(status=206, headers=headers)
        else:
            try:
                handle.seek(start)
            except (OSError, ValueError, NotImplementedError):
                handle.close()
                raise Http404('文件暂不可读取。') from None

            def body():
                remaining = end - start + 1
                try:
                    while remaining:
                        value = handle.read(min(64 * 1024, remaining))
                        if not value:
                            break
                        remaining -= len(value)
                        yield value
                finally:
                    handle.close()

            response = StreamingHttpResponse(body(), status=206, headers=headers)
            response._resource_closers.append(handle.close)
    elif request.method == 'HEAD':
        handle.close()
        response = HttpResponse(headers={**headers, 'Content-Length': str(size)})
    else:
        response = FileResponse(handle, headers={**headers, 'Content-Length': str(size)})
    return private_response_headers(response, filename=filename or name,
        as_attachment=as_attachment, content_type=content_type)
