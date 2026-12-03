#!/bin/sh
set -e
exec uvicorn app.main:create_production_app --factory --host 0.0.0.0 --port "${PORT:-3020}"
