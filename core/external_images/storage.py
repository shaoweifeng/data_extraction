"""Private files with unified data-root-relative keys."""
from django.utils.deconstruct import deconstructible
from core.storage_backend import PrivateDataStorage


@deconstructible
class ExternalImageStorage(PrivateDataStorage):
    namespace = 'platform/external_images'


external_image_storage = ExternalImageStorage()
