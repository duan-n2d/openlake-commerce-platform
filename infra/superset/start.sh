#!/bin/sh
set -eu
superset db upgrade
superset init
python /app/openlake/superset/bootstrap.py
exec gunicorn --bind 0.0.0.0:8088 --workers 2 --timeout 120 'superset.app:create_app()'
