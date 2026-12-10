"""Extensible, project-scoped storage keys under one private data root."""
import os
import re
import shutil
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from platform_backend.storage_paths import STORAGE_DOMAINS, absolute_path

PROJECT_DOMAINS = {
    'media': '', 'screening': 'screening/imports', 'fulltext': 'fulltext',
    'qa_fulltext': 'fulltext', 'rescreen_imports': 'rescreening/imports',
    'rescreen_exports': 'rescreening/exports', 'workspaces': 'tasks',
}
STAGE_NAMES = {'SEARCH': 'search', 'SCREEN_1': 'screening', 'SCREEN_2': 'rescreening',
    'QUALITY': 'quality', 'EXTRACT': 'extraction', 'META': 'meta'}


def data_root():
    # MEDIA_ROOT is Django's internal alias for the single root, not an env option.
    value = getattr(settings, 'PLATFORM_STORAGE_ROOT', '') or settings.MEDIA_ROOT
    path = absolute_path(value, settings.BASE_DIR)
    resolved = path.resolve()
    if resolved in (Path(resolved.anchor), Path(settings.BASE_DIR).resolve()):
        raise ImproperlyConfigured('PLATFORM_STORAGE_ROOT must name a dedicated data directory.')
    return Path(os.path.abspath(path))


def relative_storage_key(path):
    """Persist portable keys, so mounting the same tree elsewhere needs no DB rewrites."""
    return Path(path).resolve().relative_to(data_root().resolve()).as_posix()


def storage_root(key):
    """All backends use identical root-relative keys, including object storage."""
    if key not in STORAGE_DOMAINS:
        raise KeyError(key)
    return data_root()


def storage_roots():
    """Physical inventory / backup boundaries: scan the data tree exactly once."""
    return {'data': data_root()}


def component(value):
    value = str(value)
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]*', value):
        raise ValueError('Invalid storage key component.')
    return value


def project_prefix(project_id):
    if isinstance(project_id, bool) or not str(project_id).isdigit() or int(project_id) < 1:
        raise ValueError('Invalid project ID for storage path.')
    return f'projects/{int(project_id)}'


def project_key(project_id, *parts):
    return '/'.join([project_prefix(project_id), *(component(part) for part in parts)])


def project_directory(key, project_id):
    return data_root() / project_prefix(project_id) / PROJECT_DOMAINS[key]


def platform_key(feature, *parts):
    return '/'.join(['platform', component(feature), *(component(part) for part in parts)])


def platform_directory(key):
    return data_root() / platform_key(key)


def generated_project_key(project_id, feature, category, filename):
    suffix = Path(str(filename).replace('\\', '/')).suffix.lower()
    if not re.fullmatch(r'\.[a-zA-Z0-9]{1,16}', suffix):
        suffix = ''
    return f'{project_key(project_id, feature, category)}/{uuid4().hex}{suffix}'


def task_directory(project_id, task_id):
    if isinstance(task_id, bool) or not str(task_id).isdigit() or int(task_id) < 1:
        raise ValueError('Invalid task ID for storage path.')
    return project_directory('workspaces', project_id) / str(int(task_id))


def storage_path_is_safe(path):
    """A shared root must not permit aliases into another project's subtree."""
    root = data_root()
    path = Path(path)
    try:
        relative = path.relative_to(root)
    except ValueError:
        return False
    current = root
    if current.is_symlink():
        return False
    for part in relative.parts:
        current /= part
        if current.is_symlink():
            return False
    return path.resolve().is_relative_to(root.resolve())


def ensure_private_directory(path):
    """Create managed directories lazily, without following descendant symlinks."""
    path = Path(path)
    root = data_root()
    relative = path.relative_to(root)
    if root.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError('Storage directory escapes the configured data root.')
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    current = root
    for part in relative.parts:
        current /= part
        if current.is_symlink():
            raise ValueError('Storage directories must not contain symlink aliases.')
        current.mkdir(exist_ok=True, mode=0o700)
    return path


def scratch_directory(project_id, feature, *, task_id=None):
    """Application-owned temporary bodies, removed by each caller's context manager."""
    path = (task_directory(project_id, task_id) / 'temporary' if task_id
        else data_root() / project_key(project_id, feature, 'temporary'))
    return ensure_private_directory(path)


def remove_project_directory(key, project_id):
    path = project_directory(key, project_id)
    root = data_root()
    if not path.resolve().is_relative_to(root.resolve()):
        return False
    current = root
    for part in path.relative_to(root).parts:
        current /= part
        if current.is_symlink():
            return False
    if path.is_dir():
        shutil.rmtree(path)
        return True
    return False


def iter_local_files(root):
    """Yield regular files only; never follow symlinks or hide scan errors."""
    root = Path(root)
    if root.is_symlink() or (root.is_relative_to(data_root()) and not storage_path_is_safe(root)):
        raise ValueError('Storage inspection does not follow symlink aliases.')
    if not root.exists():
        return
    def fail(error):
        raise error
    for directory, dirs, files in os.walk(root, followlinks=False, onerror=fail):
        dirs[:] = sorted(name for name in dirs if not (Path(directory) / name).is_symlink())
        for name in sorted(files):
            path = Path(directory) / name
            if path.is_file() and not path.is_symlink():
                yield path


def validate_storage_roots():
    root = data_root().resolve()
    public = [settings.STATIC_ROOT, getattr(settings, 'WHITENOISE_ROOT', '')]
    public += [p[1] if isinstance(p, (list, tuple)) else p for p in settings.STATICFILES_DIRS]
    return ['data overlaps a public static directory' for value in filter(None, public)
        if root.is_relative_to(Path(value).resolve()) or Path(value).resolve().is_relative_to(root)]


def project_path_candidates(value, project_id):
    """Only this project's current task tree may be read as logs/checkpoints."""
    if not value:
        return []
    path = Path(value)
    if not path.is_absolute():
        path = data_root() / path
    try:
        if not storage_path_is_safe(path):
            return []
        resolved = path.resolve()
        root = project_directory('workspaces', project_id).resolve()
        return [resolved] if resolved.is_relative_to(root) else []
    except (OSError, ValueError, RuntimeError):
        return []


def existing_project_file(value, project_id):
    return next((path for path in project_path_candidates(value, project_id) if path.is_file()), None)
