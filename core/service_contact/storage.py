"""Private files with unified data-root-relative keys."""
from django.utils.deconstruct import deconstructible
from core.storage_backend import PrivateDataStorage


@deconstructible
class ServiceContactStorage(PrivateDataStorage):
    namespace = 'platform/service_contact'


service_contact_storage = ServiceContactStorage()
