"""Default private file backend. Feature-specific storage keys live in storage_layout."""
from django.core.files.storage import FileSystemStorage
from pathlib import Path
from core.storage_layout import data_root, ensure_private_directory


class PrivateDataStorage(FileSystemStorage):
    namespace = 'projects'
    project_relation = 'project_id'

    def __init__(self, **kwargs):
        kwargs.setdefault('base_url', None)
        kwargs.setdefault('file_permissions_mode', 0o600)
        kwargs.setdefault('directory_permissions_mode', 0o700)
        super().__init__(**kwargs)

    @property
    def base_location(self):
        return str(data_root())

    @property
    def location(self):
        return self.base_location

    @property
    def base_url(self):
        return None

    def _save(self, name, content):
        ensure_private_directory(Path(self.path(name)).parent)
        return super()._save(name, content)

    def resource_prefix(self, instance):
        if self.namespace != 'projects':
            return self.namespace + '/'
        from core.storage_layout import project_prefix
        owner = instance
        for part in self.project_relation.split('.'):
            owner = getattr(owner, part)
        return project_prefix(owner) + '/'

    def url(self, name):
        raise ValueError('Private file; use the authorized resource API.')
