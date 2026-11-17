#!/bin/sh
# Install or update the poller as a launchd agent. Run from the repo root on the home server.
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LABEL=com.intern-radar.poller
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

cd "$ROOT"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:$PATH"
[ -f homeserver/.env ] || { echo "homeserver/.env missing; copy homeserver/.env.example and fill it in"; exit 1; }
uv venv -q --allow-existing --python 3.12
uv pip install -q -e '.[ig]'
mkdir -p homeserver/var "$HOME/Library/LaunchAgents"

sed "s#__ROOT__#$ROOT#g" homeserver/$LABEL.plist > "$PLIST"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "started $LABEL; logs: $ROOT/homeserver/var/radar.log"
