#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
ICON_SOURCE="$PROJECT_DIR/packaging/sniper.png"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
APP_DIR="$DATA_HOME/applications"
ICON_DIR="$DATA_HOME/icons/hicolor/256x256/apps"
DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
APP_LAUNCHER="$APP_DIR/sniper.desktop"

mkdir -p "$APP_DIR" "$ICON_DIR"
install -m 0644 "$ICON_SOURCE" "$ICON_DIR/sniper.png"

cat > "$APP_LAUNCHER" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=SNIper
Comment=Start or stop the local GNOME proxy
Exec=python3 $PROJECT_DIR/src/run_sniper.py
Path=$PROJECT_DIR
TryExec=python3
Icon=sniper
Terminal=false
Categories=Network;
StartupNotify=true
StartupWMClass=sniper
EOF
chmod 0755 "$APP_LAUNCHER"

if [[ -n "$DESKTOP_DIR" && -d "$DESKTOP_DIR" ]]; then
    DESKTOP_LAUNCHER="$DESKTOP_DIR/SNIper.desktop"
    install -m 0755 "$APP_LAUNCHER" "$DESKTOP_LAUNCHER"
    if command -v gio >/dev/null 2>&1; then
        gio set "$DESKTOP_LAUNCHER" metadata::trusted true || true
    fi
fi

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APP_DIR" >/dev/null 2>&1 || true
fi

printf 'Installed SNIper in the Applications menu.\n'
if [[ -n "$DESKTOP_DIR" && -d "$DESKTOP_DIR" ]]; then
    printf 'Added a desktop icon at %s/SNIper.desktop\n' "$DESKTOP_DIR"
fi
