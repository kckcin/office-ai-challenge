#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

echo "Starting Postgres..."
docker compose up -d postgres

if command -v nc >/dev/null 2>&1 && nc -z localhost 6379 2>/dev/null; then
  echo "Redis already listening on localhost:6379 (skipping compose redis)."
else
  echo "Starting Redis on localhost:6380..."
  docker compose up -d redis
fi

echo "Waiting for Postgres health..."
for _ in $(seq 1 30); do
  if docker compose exec -T postgres pg_isready -U meta -d meta_campaign >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

echo ""
docker compose ps
echo ""
if nc -z localhost 5432 2>/dev/null; then
  echo "Postgres: OK (localhost:5432)"
else
  echo "Postgres: NOT reachable on localhost:5432"
  echo "Fix: docker compose down && docker compose up -d postgres"
  exit 1
fi

if nc -z localhost 6379 2>/dev/null; then
  echo "Redis: OK (localhost:6379)"
elif nc -z localhost 6380 2>/dev/null; then
  echo "Redis: OK (localhost:6380) — set REDIS_URL=redis://localhost:6380/0 in .env"
else
  echo "Redis: NOT reachable"
  exit 1
fi

echo "Infrastructure ready. Run: uvicorn src.main:app --reload"
