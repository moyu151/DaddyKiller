#!/usr/bin/env bash
set -euo pipefail

# Auto-sync script for DaddyKillerBOT on VPS
# Usage (crontab -e):
#   * * * * * /opt/dk.wocao.club/deploy/sync.sh >> /var/log/daddykiller-sync.log 2>&1

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVICE_NAME="${SERVICE_NAME:-daddykiller}"
BRANCH="${BRANCH:-main}"
LOCK_FILE="/tmp/daddykiller-sync.lock"

exec 9>"$LOCK_FILE"
if ! flock -n 9; then
    exit 0
fi

cd "$APP_DIR"

git fetch -q origin "$BRANCH"

LOCAL_SHA="$(git rev-parse HEAD)"
REMOTE_SHA="$(git rev-parse "origin/$BRANCH")"

if [ "$LOCAL_SHA" = "$REMOTE_SHA" ]; then
    exit 0
fi

echo "[$(date '+%Y-%m-%d %H:%M:%S')] Updating $LOCAL_SHA -> $REMOTE_SHA"

REQ_CHANGED=0
if git diff --name-only "$LOCAL_SHA" "$REMOTE_SHA" | grep -qx "requirements.txt"; then
    REQ_CHANGED=1
fi

git pull -q --ff-only origin "$BRANCH"

if [ "$REQ_CHANGED" -eq 1 ] && [ -x "$APP_DIR/.venv/bin/pip" ]; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] requirements.txt changed, installing dependencies..."
    "$APP_DIR/.venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"
fi

systemctl restart "$SERVICE_NAME"
echo "[$(date '+%Y-%m-%d %H:%M:%S')] Sync complete and $SERVICE_NAME restarted."
