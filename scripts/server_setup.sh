#!/usr/bin/env bash
# One-time (and safely repeatable) server setup. Run from the laptop:
#   ssh amnezia 'bash -s' < scripts/server_setup.sh
# Touches nothing outside /opt/gymstatistics, the `gym` user and one systemd unit:
# no timezone, firewall, docker or VPN changes.
set -euo pipefail

REPO_URL="${REPO_URL:-https://github.com/nirvana230129/GymStatistics.git}"
BASE=/opt/gymstatistics
APP=$BASE/app
DATA=$BASE/data

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq git python3-venv

if ! id gym >/dev/null 2>&1; then
    useradd --system --home-dir "$BASE" --create-home --shell /usr/sbin/nologin gym
fi
install -d -o gym -g gym "$DATA" "$DATA/backups" "$DATA/mpl"

if [ ! -d "$APP/.git" ]; then
    runuser -u gym -- git clone "$REPO_URL" "$APP"
else
    runuser -u gym -- git -C "$APP" pull --ff-only
fi

runuser -u gym -- python3 -m venv "$APP/.venv"
runuser -u gym -- "$APP/.venv/bin/pip" install -q --upgrade pip
runuser -u gym -- "$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt"

install -m 644 "$APP/deploy/gymbot.service" /etc/systemd/system/gymbot.service
systemctl daemon-reload
systemctl enable gymbot >/dev/null

echo "Setup done. Still to do before 'systemctl start gymbot':"
echo "  1. $APP/.env with TELEGRAM_BOT_TOKEN and TELEGRAM_ALLOWED_USER_ID (chmod 600, owner gym)"
echo "  2. the database at $DATA/gym_tracker.db (owner gym)"
