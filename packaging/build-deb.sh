#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
DEST_DIR="${1:-$PROJECT_DIR/dist}"
CONTROL_FILE="$PROJECT_DIR/packaging/debian/control"
VERSION="$(sed -n 's/^Version: //p' "$CONTROL_FILE")"
PACKAGE="sniper-linux_${VERSION}_all.deb"

if ! command -v dpkg-deb >/dev/null 2>&1; then
    printf 'dpkg-deb is required to build this package.\n' >&2
    exit 1
fi

mkdir -p "$DEST_DIR" "$PROJECT_DIR/work"
BUILD_ROOT="$(mktemp -d "$PROJECT_DIR/work/deb-build.XXXXXX")"
cleanup() {
    python3 - "$BUILD_ROOT" <<'PY'
import shutil
import sys
from pathlib import Path
shutil.rmtree(Path(sys.argv[1]), ignore_errors=True)
PY
}
trap cleanup EXIT

ROOT="$BUILD_ROOT/root"
mkdir -p "$ROOT/DEBIAN" \
         "$ROOT/usr/lib/sniper-linux" \
         "$ROOT/usr/lib/sniper-linux/packaging" \
         "$ROOT/usr/bin" \
         "$ROOT/usr/share/applications" \
         "$ROOT/usr/share/icons/hicolor/256x256/apps"
install -m 0644 "$CONTROL_FILE" "$ROOT/DEBIAN/control"
python3 - "$PROJECT_DIR/src" "$ROOT/usr/lib/sniper-linux/src" <<'PY'
import shutil
import sys
from pathlib import Path

shutil.copytree(
    Path(sys.argv[1]), Path(sys.argv[2]),
    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
)
PY
install -m 0644 "$PROJECT_DIR/LICENSE" "$ROOT/usr/lib/sniper-linux/LICENSE"
install -m 0644 "$PROJECT_DIR/README-LINUX.md" "$ROOT/usr/lib/sniper-linux/README-LINUX.md"
install -m 0644 "$PROJECT_DIR/packaging/SNIper.ico" \
    "$ROOT/usr/lib/sniper-linux/packaging/SNIper.ico"
install -m 0644 "$PROJECT_DIR/packaging/sniper.png" \
    "$ROOT/usr/lib/sniper-linux/packaging/sniper.png"
install -m 0644 "$PROJECT_DIR/packaging/sniper.png" \
    "$ROOT/usr/share/icons/hicolor/256x256/apps/sniper.png"

cat > "$ROOT/usr/bin/sniper-linux" <<'EOF'
#!/bin/sh
exec /usr/bin/python3 /usr/lib/sniper-linux/src/run_sniper.py "$@"
EOF
chmod 0755 "$ROOT/usr/bin/sniper-linux"

cat > "$ROOT/usr/share/applications/sniper.desktop" <<'EOF'
[Desktop Entry]
Version=1.0
Type=Application
Name=SNIper
Comment=Start or stop the local GNOME proxy
Exec=/usr/bin/sniper-linux
TryExec=/usr/bin/sniper-linux
Icon=sniper
Terminal=false
Categories=Network;
StartupNotify=true
StartupWMClass=sniper
EOF
chmod 0644 "$ROOT/usr/share/applications/sniper.desktop"

find "$ROOT" -type d -exec chmod 0755 {} +
find "$ROOT" -type f -exec chmod 0644 {} +
chmod 0755 "$ROOT/usr/bin/sniper-linux"

dpkg-deb --build --root-owner-group "$ROOT" "$BUILD_ROOT/$PACKAGE"
install -m 0644 "$BUILD_ROOT/$PACKAGE" "$DEST_DIR/$PACKAGE"
printf 'Built %s\n' "$DEST_DIR/$PACKAGE"
