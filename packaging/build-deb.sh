#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
DEST_DIR="${1:-$PROJECT_DIR/dist}"
CONTROL_FILE="$PROJECT_DIR/packaging/debian/control"
VERSION="$(sed -n 's/^Version: //p' "$CONTROL_FILE")"
PACKAGE="helloshard-linux_${VERSION}_all.deb"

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
         "$ROOT/usr/lib/helloshard-linux" \
         "$ROOT/usr/lib/helloshard-linux/packaging" \
         "$ROOT/usr/bin" \
         "$ROOT/usr/share/applications" \
         "$ROOT/usr/share/icons/hicolor/256x256/apps" \
         "$ROOT/usr/share/icons/hicolor/scalable/apps"
install -m 0644 "$CONTROL_FILE" "$ROOT/DEBIAN/control"
python3 - "$PROJECT_DIR/src" "$ROOT/usr/lib/helloshard-linux/src" <<'PY'
import shutil
import sys
from pathlib import Path

shutil.copytree(
    Path(sys.argv[1]), Path(sys.argv[2]),
    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
)
PY
install -m 0644 "$PROJECT_DIR/LICENSE" "$ROOT/usr/lib/helloshard-linux/LICENSE"
install -m 0644 "$PROJECT_DIR/README-LINUX.md" "$ROOT/usr/lib/helloshard-linux/README-LINUX.md"
install -m 0644 "$PROJECT_DIR/packaging/helloshard.png" \
    "$ROOT/usr/lib/helloshard-linux/packaging/helloshard.png"
install -m 0644 "$PROJECT_DIR/packaging/helloshard-header.png" \
    "$ROOT/usr/lib/helloshard-linux/packaging/helloshard-header.png"
install -m 0644 "$PROJECT_DIR/packaging/helloshard.png" \
    "$ROOT/usr/share/icons/hicolor/256x256/apps/helloshard.png"
install -m 0644 "$PROJECT_DIR/packaging/helloshard.svg" \
    "$ROOT/usr/share/icons/hicolor/scalable/apps/helloshard.svg"

cat > "$ROOT/usr/bin/helloshard" <<'EOF'
#!/bin/sh
exec /usr/bin/python3 /usr/lib/helloshard-linux/src/run_helloshard.py "$@"
EOF
chmod 0755 "$ROOT/usr/bin/helloshard"

cat > "$ROOT/usr/share/applications/helloshard.desktop" <<'EOF'
[Desktop Entry]
Version=1.0
Type=Application
Name=HelloShard
Comment=Start or stop the local GNOME proxy
Exec=/usr/bin/helloshard
TryExec=/usr/bin/helloshard
Icon=helloshard
Terminal=false
Categories=Network;
StartupNotify=true
StartupWMClass=helloshard
EOF
chmod 0644 "$ROOT/usr/share/applications/helloshard.desktop"

find "$ROOT" -type d -exec chmod 0755 {} +
find "$ROOT" -type f -exec chmod 0644 {} +
chmod 0755 "$ROOT/usr/bin/helloshard"

dpkg-deb --build --root-owner-group "$ROOT" "$BUILD_ROOT/$PACKAGE"
install -m 0644 "$BUILD_ROOT/$PACKAGE" "$DEST_DIR/$PACKAGE"
printf 'Built %s\n' "$DEST_DIR/$PACKAGE"
