"""Django's large request uploads share the private data root."""
from django.core.files.uploadedfile import TemporaryUploadedFile, UploadedFile
from django.core.files.uploadhandler import TemporaryFileUploadHandler, FileUploadHandler
from django.core.files import temp as tempfile
from pathlib import Path

from core.storage_layout import data_root, ensure_private_directory


class DataTemporaryUploadedFile(TemporaryUploadedFile):
    def __init__(self, name, content_type, size, charset, content_type_extra=None):
        folder = data_root() / 'platform' / 'temporary' / 'uploads'
        ensure_private_directory(folder)
        suffix = Path(name).suffix
        file = tempfile.NamedTemporaryFile(suffix='.upload' + suffix, dir=folder)
        # Skip TemporaryUploadedFile.__init__, which chooses settings.FILE_UPLOAD_TEMP_DIR.
        UploadedFile.__init__(self, file, name, content_type, size, charset, content_type_extra)


class DataTemporaryFileUploadHandler(TemporaryFileUploadHandler):
    def new_file(self, *args, **kwargs):
        # Initialize the upload metadata without creating a temporary body elsewhere.
        FileUploadHandler.new_file(self, *args, **kwargs)
        self.file = DataTemporaryUploadedFile(self.file_name, self.content_type, 0,
            self.charset, self.content_type_extra)
