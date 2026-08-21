#!/bin/sh
set -e
# a stable DJANGO_SECRET_KEY in Render's environment keeps logins across restarts; otherwise a fresh one per boot
export DJANGO_SECRET_KEY="${DJANGO_SECRET_KEY:-$(python -c 'import secrets; print(secrets.token_urlsafe(50))')}"
cd /app/backend
python manage.py migrate --noinput
python manage.py create_demo_user > /dev/null      # demo / Demo@12345; the free disk is wiped on every restart
exec gunicorn backend.wsgi:application --bind "0.0.0.0:${PORT:-10000}" \
    --worker-class gthread --workers 1 --threads 8 --timeout 600
