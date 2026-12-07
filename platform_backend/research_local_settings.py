"""Persistent local development profile; never use this profile for public hosting."""
from .settings import *  # noqa: F401,F403

DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3',
    'NAME': BASE_DIR / 'work' / 'research-local.sqlite3', 'OPTIONS': {'timeout': 30}}}
RESEARCH_LOCAL_EXECUTOR = True
PLAN_FREE_PROJECT_LIMIT = -1
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True
CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}
EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'
ACCOUNT_RATE_LIMIT_ENABLED = False
REQUIRE_EMAIL_VERIFICATION = False
DEBUG = True
ALLOWED_HOSTS = ['127.0.0.1', 'localhost', 'testserver']

# Always read the latest Vite index/assets during local iteration.
from copy import deepcopy
TEMPLATES = deepcopy(TEMPLATES)
for _template_backend in TEMPLATES:
    if _template_backend['BACKEND'] == 'django.template.backends.django.DjangoTemplates':
        _template_backend['APP_DIRS'] = False
        _template_backend.setdefault('OPTIONS', {})['loaders'] = [
            'django.template.loaders.filesystem.Loader',
            'django.template.loaders.app_directories.Loader',
        ]
WHITENOISE_AUTOREFRESH = True
WHITENOISE_MAX_AGE = 0
