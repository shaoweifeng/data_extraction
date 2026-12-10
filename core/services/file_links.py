"""Stable resource URLs and read-time adaptation of historical media links.

No filesystem probing, external HTTP, DB writes or anonymous path fallback.
"""
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit

from django.conf import settings
from django.urls import reverse


FILE_LINK_FIELDS = frozenset({
    'file_url', 'image_url', 'traffic_light_image', 'proportion_image',
    'excel_url', 'download_url',
})


def data_file_url(data_file, *, inline=False, project_id=None):
    if not data_file or not data_file.file:
        return None
    if project_id is not None and data_file.project_id != project_id:
        return None
    return reverse('file-preview' if inline else 'file-download', args=[data_file.pk])


def valid_legacy_name(name):
    return bool(isinstance(name, str) and name and '\\' not in name and '\x00' not in name
        and not PurePosixPath(name).is_absolute()
        and not any(part in ('', '.', '..') for part in name.split('/')))


def _legacy_media_path(url):
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url)
        if parts.scheme and parts.scheme not in ('http', 'https'):
            return None
        path = unquote(parts.path)
        prefix = urlsplit(settings.MEDIA_URL).path
        if prefix.startswith('/') and prefix.endswith('/') and path.startswith(prefix):
            return path[len(prefix):]
    except ValueError:
        pass
    return None


def legacy_media_name(url):
    name = _legacy_media_path(url)
    return name if valid_legacy_name(name) else None


def adapt_legacy_file_links(payload, project_id):
    """Replace known URL fields using only DataFile records of this project.

    Used on task result reads: DB snapshots remain intact. Missing/foreign paths
    become null, never an unguarded link. Other fields and inline chart data stay intact.
    """
    from core.models import DataFile
    names = set()
    has_legacy = False

    def collect(value):
        nonlocal has_legacy
        if isinstance(value, dict):
            for key, item in value.items():
                if key in FILE_LINK_FIELDS:
                    has_legacy = has_legacy or _legacy_media_path(item) is not None
                    name = legacy_media_name(item)
                    if name:
                        names.add(name)
                elif isinstance(item, (dict, list)):
                    collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)

    collect(payload)
    if not has_legacy:
        return payload
    files = {row.file.name: row for row in DataFile.objects.filter(
        project_id=project_id, file__in=names).only('pk', 'project_id', 'file')}

    def adapt(value):
        if isinstance(value, dict):
            result = {}
            for key, item in value.items():
                name = legacy_media_name(item) if key in FILE_LINK_FIELDS else None
                result[key] = (data_file_url(files.get(name), inline=key not in ('excel_url', 'download_url'))
                    if key in FILE_LINK_FIELDS and _legacy_media_path(item) is not None else adapt(item))
            return result
        if isinstance(value, list):
            return [adapt(item) for item in value]
        return value

    return adapt(payload)


def public_log_metadata(value):
    if not isinstance(value, dict):
        return value
    return {key: item for key, item in value.items()
        if key not in ('log_file', 'progress_file', 'checkpoint_file', 'workspace')}
