#!/usr/bin/env bash
# Copy the production database into dev_data/gym.db for local work with the dev bot.
# The file holds real data: it stays out of git (dev_data/ is ignored).
set -euo pipefail

HOST="${DEPLOY_HOST:-amnezia}"
cd "$(dirname "$0")/.."
mkdir -p dev_data

ssh "$HOST" "runuser -u gym -- /opt/gymstatistics/app/.venv/bin/python - <<'PY'
import sqlite3
source = sqlite3.connect('file:/opt/gymstatistics/data/gym_tracker.db?mode=ro', uri=True)
target = sqlite3.connect('/tmp/gym_pull.db')
source.backup(target)
target.close()
PY"
scp -q "$HOST:/tmp/gym_pull.db" dev_data/gym.db
ssh "$HOST" 'rm -f /tmp/gym_pull.db'
echo "Saved to dev_data/gym.db. In the local .env set:"
echo "  GYM_DB_PATH=dev_data/gym.db"
echo "  GYM_STATE_PATH=dev_data/bot_state.pickle"
echo "  GYM_BACKUP_DIR=dev_data/backups"
