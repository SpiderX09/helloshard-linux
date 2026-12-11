#!/usr/bin/env bash
set -euo pipefail

DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
APP_DIR="$DATA_HOME/applications"
ICON_FILE="$DATA_HOME/icons/hicolor/256x256/apps/helloshard.png"
OLD_ICON_FILE="$DATA_HOME/icons/hicolor/256x256/apps/sniper.png"
SVG_ICON_FILE="$DATA_HOME/icons/hicolor/scalable/apps/helloshard.svg"
DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || true)"

python3 - "$APP_DIR/io.github.SpiderX09.HelloShard.desktop" "$APP_DIR/helloshard.desktop" "$APP_DIR/sniper.desktop" \
    "$APP_DIR/sniper-linux.desktop" "$ICON_FILE" "$OLD_ICON_FILE" "$SVG_ICON_FILE" \
    "${DESKTOP_DIR:+$DESKTOP_DIR/HelloShard.desktop}" \
    "${DESKTOP_DIR:+$DESKTOP_DIR/SNIper.desktop}" <<'PY'
import sys
from pathlib import Path

for name in sys.argv[1:]:
    if name:
        Path(name).unlink(missing_ok=True)
PY

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APP_DIR" >/dev/null 2>&1 || true
fi

printf 'Removed HelloShard app-menu entries and desktop icons.\n'
