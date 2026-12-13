#!/bin/bash

set -euo pipefail

if [ -f .env ]; then
    # Export only the vars we need, safely handling special characters
    export POSTGRES_USER=$(grep -E '^POSTGRES_USER=' .env | head -1 | cut -d'=' -f2-)
    export POSTGRES_DB=$(grep -E '^POSTGRES_DB=' .env | head -1 | cut -d'=' -f2-)
    export REDIS_PASSWORD=$(grep -E '^REDIS_PASSWORD=' .env | head -1 | cut -d'=' -f2-)
fi

IMAGE_TAG="${IMAGE_TAG:-${1:-latest}}"
export IMAGE_TAG

PREVIOUS_TAG_FILE="$HOME/.homepage_previous_tag"

# Logging helper
log() {
    echo "$(date '+%Y-%m-%d %H:%M:%S') $1"
}

log "🚀 Starting deployment..."

log "📦 Ensuring database and Redis are running..."
docker compose -f docker-compose.prod.yml up -d db redis

log "⏳ Waiting for database to be ready..."
for i in $(seq 1 30); do
  if docker compose -f docker-compose.prod.yml exec -T db pg_isready -U ${POSTGRES_USER:-homepage_app} -d ${POSTGRES_DB:-homepage} > /dev/null 2>&1; then
    break
  fi
  if [ "$i" -eq 30 ]; then
    log "❌ Database not ready after 60s"
    exit 1
  fi
  sleep 2
done

log "🔧 Ensuring TimescaleDB extension exists..."
docker compose -f docker-compose.prod.yml exec -T db psql -U ${POSTGRES_USER:-homepage_app} -d ${POSTGRES_DB:-homepage} -c "CREATE EXTENSION IF NOT EXISTS timescaledb;" || true

# Save the current tag for rollback
PREVIOUS_TAG=$(docker compose -f docker-compose.prod.yml ps --format '{{.Image}}' 2>/dev/null | grep 'homepage-web' | head -1 | sed 's/.*://' || echo "")
if [ -n "$PREVIOUS_TAG" ]; then
    echo "$PREVIOUS_TAG" > "$PREVIOUS_TAG_FILE"
    log "🔖 Previous tag saved: $PREVIOUS_TAG"
else
    log "⚠️  No previous tag found. This could be the first deployment."
fi

log "🐋 Pulling new image: $IMAGE_TAG"
docker compose -f docker-compose.prod.yml pull web

log "📂 Running migrations..."
# Repair: an earlier step here faked dashboard back to 0005 on every deploy, which
# unrecorded 0006-0008 although their tables exist. Re-record them only in that
# exact state (table present, 0006 unrecorded); otherwise this does nothing.
if docker compose -f docker-compose.prod.yml run --rm web python manage.py shell -c "
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder
applied = MigrationRecorder(connection).applied_migrations()
broken = 'dashboard_gridreading' in connection.introspection.table_names() and ('dashboard', '0006_gridreading_gridquarterhour') not in applied
raise SystemExit(0 if broken else 1)
"; then
    log "🩹 Re-recording dashboard migrations 0006-0008 that already ran..."
    docker compose -f docker-compose.prod.yml run --rm web python manage.py migrate dashboard 0008_drop_visitor_page_views --fake
fi
if ! docker compose -f docker-compose.prod.yml run --rm web python manage.py migrate; then
    log "❌ Migration failed. Aborting deployment to avoid downtime."
    exit 1
fi

log "📊 Backfilling today's spot prices..."
docker compose -f docker-compose.prod.yml run --rm web python manage.py shell -c "
import datetime, zoneinfo
from dashboard.services.energinet import fetch_spot_prices_for_range
CPH = zoneinfo.ZoneInfo('Europe/Copenhagen')
from django.utils import timezone
now = timezone.now().astimezone(CPH)
today = now.strftime('%Y-%m-%d')
tomorrow = (now.replace(hour=0,minute=0,second=0,microsecond=0) + datetime.timedelta(days=1)).strftime('%Y-%m-%d')
for area in ['DK1', 'DK2']:
    n = fetch_spot_prices_for_range(today, tomorrow, area)
    print(f'{area}: {n} records for {today}')
" || true

log "🎨 Collecting static files..."
docker compose -f docker-compose.prod.yml run --rm web python manage.py collectstatic --noinput

log "🚀 Deploying containers..."
docker compose -f docker-compose.prod.yml up -d

log "🔄 Reloading nginx config..."
docker compose -f docker-compose.prod.yml exec -T nginx nginx -s reload || docker compose -f docker-compose.prod.yml restart nginx

log "⏳ Waiting for containers to pass health check..."
for i in $(seq 1 30); do
    if docker compose -f docker-compose.prod.yml exec -T web python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health/')" > /dev/null 2>&1; then
        log "✅ Health check passed. Deployment successful!"
        break
    fi
    if [ "$i" -eq 30 ]; then
        log "❌ Health check failed after 60s. Rolling back..."
        bash "$(dirname "$0")/rollback.sh"
        exit 1
    fi
    sleep 2
done

log "🧹 Cleaning up unused Docker images..."
docker image prune -f --filter "until=168h"

log "✅ Deployment completed successfully!"
