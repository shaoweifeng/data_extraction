"""Checksummed, resumable copy plans. No source deletion, config edits or DB writes."""
import hashlib
import json
import os
import shutil
import tempfile
import re
from pathlib import Path, PurePosixPath

from django.conf import settings
from platform_backend.storage_paths import storage_defaults
from core.storage_layout import iter_local_files, storage_roots, validate_storage_roots


def assert_no_symlinks(root):
    if not Path(root).exists():
        return
    def fail(error):
        raise error
    for directory, dirs, files in os.walk(root, followlinks=False, onerror=fail):
        if any((Path(directory) / name).is_symlink() for name in dirs + files):
            raise ValueError('Source contains symlinks; review them before preparing a complete copy plan')


def digest(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def safe_child(root, name):
    if (not isinstance(name, str) or not name or '\\' in name or '\x00' in name
            or PurePosixPath(name).is_absolute() or any(p in ('', '.', '..') for p in name.split('/'))):
        raise ValueError('Unsafe manifest path')
    path = Path(root) / name
    if path.is_symlink() or not path.resolve().is_relative_to(Path(root).resolve()):
        raise ValueError('Manifest path escapes storage root')
    return path


def _reject_overlap(sources, destinations):
    for target in destinations.values():
        target = Path(target).resolve()
        for source in sources.values():
            source = Path(source).resolve()
            if target.is_relative_to(source) or source.is_relative_to(target):
                raise ValueError('Source and destination storage roots must be disjoint')
    public = [settings.STATIC_ROOT, getattr(settings, 'WHITENOISE_ROOT', '')]
    public += [p[1] if isinstance(p, (tuple, list)) else p for p in settings.STATICFILES_DIRS]
    for target in destinations.values():
        for value in filter(None, public):
            a, b = Path(target).resolve(), Path(value).resolve()
            if a.is_relative_to(b) or b.is_relative_to(a):
                raise ValueError('Destination overlaps public static storage')


def plan(target_root, manifest):
    from core.services.storage_inventory import nonlocal_domains
    if nonlocal_domains():
        raise ValueError('Remote storage is configured; use its native migration/backup procedure')
    problems = validate_storage_roots()
    if problems:
        raise ValueError('; '.join(problems))
    sources = {key: str(path.resolve()) for key, path in storage_roots().items()}
    target_root = Path(target_root).expanduser().absolute()
    if target_root.resolve() in (Path(target_root.anchor), Path(settings.BASE_DIR).resolve()):
        raise ValueError('Choose a dedicated destination root')
    defaults = storage_defaults(settings.BASE_DIR, {'PLATFORM_STORAGE_ROOT': str(target_root)})
    destinations = {'data': defaults['MEDIA_ROOT']}
    _reject_overlap(sources, destinations)
    manifest = Path(manifest).absolute()
    for root in list(sources.values()) + list(destinations.values()):
        if manifest.resolve().is_relative_to(Path(root).resolve()):
            raise ValueError('Manifest must be outside source and destination data roots')
    rows = []
    for key, root in sources.items():
        assert_no_symlinks(root)
        for path in iter_local_files(root):
            size = path.stat().st_size
            checksum = digest(path)
            if path.stat().st_size != size:
                raise ValueError('Source changed during planning; stop writers first')
            rows.append({'domain': key, 'name': path.relative_to(root).as_posix(), 'size': size, 'sha256': checksum})
    value = {'version': 2, 'sources': sources, 'destinations': destinations, 'files': rows,
        'configuration': {'PLATFORM_STORAGE_ROOT': str(target_root)},
        'source_files_deleted': False}
    # Never overwrite an already reviewed plan or silently create a different one.
    with manifest.open('x', encoding='utf-8') as output:
        os.chmod(manifest, 0o600)
        json.dump(value, output, ensure_ascii=False, indent=2)
    return value


def load_plan(manifest):
    with Path(manifest).open(encoding='utf-8') as source:
        data = json.load(source)
    keys = {'data'}
    current = {key: str(path.resolve()) for key, path in storage_roots().items()}
    if data.get('version') != 2 or data.get('sources') != current or set(data.get('destinations', {})) != keys:
        raise ValueError('Manifest does not match the active source layout')
    destinations = data['destinations']
    if any(not Path(value).is_absolute() for value in destinations.values()):
        raise ValueError('Destination roots must be absolute')
    targets = list(destinations.values())
    for index, first in enumerate(targets):
        for second in targets[index + 1:]:
            a, b = Path(first).resolve(), Path(second).resolve()
            if a.is_relative_to(b) or b.is_relative_to(a):
                raise ValueError('Destination storage roots overlap')
    _reject_overlap(current, destinations)
    seen = set()
    for row in data['files']:
        key, name = row['domain'], row['name']
        if key not in keys or (key, name) in seen:
            raise ValueError('Unknown domain or duplicate manifest file')
        seen.add((key, name))
        if not isinstance(row['size'], int) or row['size'] < 0 or not re.fullmatch(r'[0-9a-f]{64}', row['sha256']):
            raise ValueError('Invalid manifest size or checksum')
        safe_child(current[key], name)
        safe_child(destinations[key], name)
    for root in current.values():
        assert_no_symlinks(root)
    actual = {(key, path.relative_to(root).as_posix()) for key, root in current.items() for path in iter_local_files(root)}
    if seen != actual:
        raise ValueError('Source inventory changed; create a new plan')
    return data


def require_stopped_writers(confirmed):
    from core.models import SystemOperationState, Task
    from core.fulltext.models import FulltextAsset
    from core.models import QAFulltextAsset
    from core.rescreening.models import RescreenImportBatch, RescreenExport, FulltextLookupJob
    from core.screening.models import ReferenceImportBatch
    if not confirmed or not SystemOperationState.objects.filter(singleton_id=1, mode='maintenance').exists():
        raise ValueError('Copy requires maintenance mode and --writers-stopped (Web, Worker, Beat, uploaders stopped)')
    if Task.objects.exclude(status__in=('completed', 'failed', 'stopped', 'superseded')).exists():
        raise ValueError('Active tasks still exist')
    for model in (FulltextAsset, QAFulltextAsset):
        if model.objects.exclude(status__in=('ready', 'failed', 'rejected')).exists():
            raise ValueError('PDF processing is not settled')
    for model, statuses in ((RescreenImportBatch, ('uploaded', 'importing', 'cancelling', 'ready')),
            (ReferenceImportBatch, ('uploaded', 'importing', 'cancelling', 'ready')),
            (RescreenExport, ('pending', 'running', 'cancelling')),
            (FulltextLookupJob, ('pending', 'running', 'cancelling'))):
        if model.objects.filter(status__in=statuses).exists():
            raise ValueError('Import, export or fulltext lookup is not settled')


def private_parents(path):
    missing = []
    current = Path(path)
    while not current.exists():
        missing.append(current)
        current = current.parent
    for directory in reversed(missing):
        directory.mkdir(mode=0o700)


def execute(manifest, *, apply=False, writers_stopped=False):
    data = load_plan(manifest)
    if apply:
        require_stopped_writers(writers_stopped)
    copied, verified = 0, 0
    for row in data['files']:
        source = safe_child(data['sources'][row['domain']], row['name'])
        target = safe_child(data['destinations'][row['domain']], row['name'])
        if source.stat().st_size != row['size'] or digest(source) != row['sha256']:
            raise ValueError('Source checksum changed; create a new plan')
        if target.exists():
            if target.stat().st_size != row['size'] or digest(target) != row['sha256']:
                raise ValueError('Destination conflict; existing file was not overwritten')
        elif not apply:
            raise ValueError('Destination incomplete; verification cannot pass')
        else:
            private_parents(target.parent)
            temporary = tempfile.NamedTemporaryFile(prefix='.storage-copy-', dir=target.parent, delete=False)
            try:
                with temporary, source.open('rb') as input_file:
                    shutil.copyfileobj(input_file, temporary, 1024 * 1024)
                    temporary.flush()
                    os.fsync(temporary.fileno())
                os.chmod(temporary.name, 0o600)
                if digest(temporary.name) != row['sha256']:
                    raise ValueError('Copy checksum mismatch')
                # Link is an atomic no-overwrite publish on the same filesystem.
                os.link(temporary.name, target)
                source_stat = source.stat()
                os.utime(target, (source_stat.st_atime, source_stat.st_mtime))
                copied += 1
            finally:
                Path(temporary.name).unlink(missing_ok=True)
        verified += 1
    # A writer appearing during the operation must not lead to a false success.
    load_plan(manifest)
    if apply:
        require_stopped_writers(writers_stopped)
        for row in data['files']:
            source = safe_child(data['sources'][row['domain']], row['name'])
            target = safe_child(data['destinations'][row['domain']], row['name'])
            if digest(source) != row['sha256'] or digest(target) != row['sha256']:
                raise ValueError('Source or destination changed during copy; verification failed')
    return {'copied': copied, 'verified': verified, 'source_files_deleted': 0, 'database_written': False}
