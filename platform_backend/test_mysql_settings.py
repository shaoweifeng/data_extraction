"""Explicitly opt-in MySQL verification; never inherit the business DB connection."""
import os
import re
from django.core.exceptions import ImproperlyConfigured
from .test_settings import *  # noqa: F401,F403

_test_host = os.environ.get('METAFLOW_TEST_MYSQL_HOST', '')
_test_name = os.environ.get('METAFLOW_TEST_MYSQL_NAME', 'test_metaflow_search')
if not _test_host or not re.fullmatch(r'test_[A-Za-z0-9_]+', _test_name):
    raise ImproperlyConfigured('请显式指定独立 METAFLOW_TEST_MYSQL_HOST，库名必须以 test_ 开头；禁止使用业务数据库。')
DATABASES = {'default': {
    'ENGINE': 'django.db.backends.mysql', 'NAME': _test_name,
    'USER': os.environ.get('METAFLOW_TEST_MYSQL_USER', 'root'),
    'PASSWORD': os.environ.get('METAFLOW_TEST_MYSQL_PASSWORD', ''),
    'HOST': _test_host, 'PORT': os.environ.get('METAFLOW_TEST_MYSQL_PORT', '3306'),
    'CONN_MAX_AGE': 0,
    'OPTIONS': {'charset': 'utf8mb4', 'init_command': "SET sql_mode='STRICT_TRANS_TABLES'"},
    'TEST': {'NAME': _test_name, 'CHARSET': 'utf8mb4'},
}}
