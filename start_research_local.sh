#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p work
export DJANGO_SETTINGS_MODULE=platform_backend.research_local_settings
export MPLCONFIGDIR="$PWD/work/matplotlib"
export XDG_CACHE_HOME="$PWD/work/cache"
venv/bin/python manage.py migrate --noinput
venv/bin/python manage.py init_research_local
echo '本地地址：http://127.0.0.1:8001'
echo '登录凭据：work/local-login.txt（仅本地使用，请勿提交或分享）'
exec venv/bin/python manage.py runserver 127.0.0.1:8001 --noreload
