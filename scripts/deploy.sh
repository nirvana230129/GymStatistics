#!/usr/bin/env bash
# Test, push and restart the bot on the server:  ./scripts/deploy.sh
# DEPLOY_HOST is the ssh host alias (default: amnezia).
set -euo pipefail

HOST="${DEPLOY_HOST:-amnezia}"
cd "$(dirname "$0")/.."

if [ "$(git branch --show-current)" != "main" ]; then
    echo "Deploy only from main." >&2; exit 1
fi
if [ -n "$(git status --porcelain)" ]; then
    echo "Commit your changes first (the server pulls from GitHub)." >&2; exit 1
fi

.venv/bin/python -m pytest -q
git push origin main
ssh "$HOST" 'bash /opt/gymstatistics/app/scripts/server_update.sh'
