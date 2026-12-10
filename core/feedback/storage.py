"""Private files with unified data-root-relative keys."""
from django.utils.deconstruct import deconstructible
from core.storage_backend import PrivateDataStorage


@deconstructible
class FeedbackStorage(PrivateDataStorage):
    namespace = 'platform/feedback'


feedback_storage = FeedbackStorage()
