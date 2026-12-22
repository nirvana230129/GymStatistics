#!/usr/bin/env bash
# Runs on the server (as root); called by scripts/deploy.sh.
set -euo pipefail

APP=/opt/gymstatistics/app

runuser -u gym -- git -C "$APP" pull --ff-only
runuser -u gym -- "$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt"
install -m 644 "$APP/deploy/gymbot.service" /etc/systemd/system/gymbot.service
systemctl daemon-reload
systemctl restart gymbot

sleep 4
if ! systemctl is-active --quiet gymbot; then
    echo "gymbot did not start:" >&2
    journalctl -u gymbot -n 30 --no-pager >&2
    exit 1
fi
journalctl -u gymbot -n 6 --no-pager
echo "OK: $(runuser -u gym -- git -C "$APP" log --oneline -1)"
