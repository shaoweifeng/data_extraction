"""Single configurable data root. Domain names describe ownership, not mounts."""
from pathlib import Path

# Logical domains are stable identifiers for storage backends and inventory.
STORAGE_DOMAINS = frozenset({
    'media', 'screening', 'fulltext', 'qa_fulltext', 'rescreen_imports',
    'rescreen_exports', 'feedback', 'external_images', 'service_contact', 'workspaces',
})


def absolute_path(value, base_dir):
    path = Path(value).expanduser()
    return path if path.is_absolute() else Path(base_dir) / path


def storage_defaults(base_dir, environ):
    root = absolute_path(environ.get('PLATFORM_STORAGE_ROOT') or Path(base_dir) / 'data', base_dir)
    # All FileFields store root-relative keys. Former per-feature env overrides
    # deliberately have no effect; splitting roots would break this contract.
    return {'MEDIA_ROOT': str(root)}
