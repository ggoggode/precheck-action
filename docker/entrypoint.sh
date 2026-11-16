#!/bin/sh
# 1) 마이그레이션 2) (옵션) 시드 3) 앱 실행
set -e

echo "[entrypoint] alembic upgrade head"
alembic upgrade head

if [ "${SEED_ON_START:-false}" = "true" ]; then
  echo "[entrypoint] seeding internal data"
  python -m app.db.seed
fi

exec "$@"
