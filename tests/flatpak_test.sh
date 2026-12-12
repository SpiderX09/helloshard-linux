#!/usr/bin/env bash
# Checks the installed Flatpak from outside its sandbox:
#   dbus-run-session -- bash tests/flatpak_test.sh
# Needs the Flatpak installed, plus the host's gsettings with the dconf backend.
# It changes this user's GNOME proxy settings, so run it in CI or a throwaway
# account, not on a desktop in use.
set -euo pipefail

APP=io.github.SpiderX09.HelloShard
ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
export XDG_CURRENT_DESKTOP=GNOME
STATE="$HOME/.local/state/sniper"
CODE=/app/lib/helloshard-linux/src
inside() { flatpak run --env=PYTHONPATH="$CODE" --command=python3 "$APP" -c "$1"; }
mode() { gsettings get org.gnome.system.proxy mode; }
step() { printf '\n== %s\n' "$1"; }
expect() {      # expect WHAT ACTUAL WANTED
    if [ "$2" != "$3" ]; then
        printf 'FAILED: %s is %s, not %s\n' "$1" "$2" "$3" >&2
        show
        exit 1
    fi
}
show() {        # what the host and the sandbox each see
    printf -- '-- on the host:\n'; gsettings list-recursively org.gnome.system.proxy | grep -E " (mode|host|port|enabled|autoconfig-url) "
    printf -- '-- in the sandbox:\n'; flatpak run --command=gsettings "$APP" list-recursively org.gnome.system.proxy | grep -E " (mode|host|port|enabled|autoconfig-url) " || true
    printf -- '-- recovery file:\n'; cat "$STATE/proxy-restore.json" 2>/dev/null || echo none
}

step "The Flatpak runs and has the right version"
# This first run also links the sandbox's dconf folder; later runs rely on it.
version="$(sed -n 's/^Version: //p' "$ROOT/packaging/debian/control")"
expect "version" "$(flatpak run "$APP" --version)" "HelloShard $version"

step "It changes the real GNOME proxy settings, then puts them back"
gsettings set org.gnome.system.proxy mode none
gsettings set org.gnome.system.proxy.http port 3128
inside 'from helloshard import linuxproxy; linuxproxy.proxy_enable("127.0.0.1:8881")'
expect "mode on the host" "$(mode)" "'manual'"
expect "https port on the host" "$(gsettings get org.gnome.system.proxy.https port)" "8881"
test -f "$STATE/proxy-restore.json"        # in the folder it shares with the deb
inside 'from helloshard import linuxproxy; print("restore:", linuxproxy.proxy_restore())'
expect "mode on the host" "$(mode)" "'none'"
expect "http port on the host" "$(gsettings get org.gnome.system.proxy.http port)" "3128"

step "After a crash, the login entry puts the settings back"
inside 'from helloshard import linuxproxy; linuxproxy.proxy_enable("127.0.0.1:8881")'
expect "mode on the host" "$(mode)" "'manual'"
flatpak run "$APP" --login        # not set to turn on at login, so it only recovers
expect "mode on the host" "$(mode)" "'none'"
test ! -e "$STATE/proxy-restore.json"

step "It shares one lock with the deb, so the two never run at once"
PYTHONPATH="$ROOT/src" python3 - "$APP" "$CODE" <<'PY' &
import subprocess, sys
from helloshard import linuxproxy
assert linuxproxy.acquire_app_lock()
code = ("from helloshard import linuxproxy; "
        "raise SystemExit(0 if linuxproxy.acquire_app_lock() is False else 1)")
result = subprocess.run(["flatpak", "run", f"--env=PYTHONPATH={sys.argv[2]}",
                         "--command=python3", sys.argv[1], "-c", code])
raise SystemExit(result.returncode)
PY
wait $!

step "Its diagnostics name the package and the real system"
inside 'from helloshard import diagnostics as d; print(d._package(), "|", d._distribution())' \
    | tee /dev/stderr | grep -q "^Flatpak | $(. /etc/os-release && echo "$PRETTY_NAME")$"

step "The interface works inside the sandbox, in English, German and Russian"
for language in en de ru; do
    xvfb-run -a flatpak run --env=GSK_RENDERER=cairo \
        --env=HELLOSHARD_TEST_LANGUAGE="$language" \
        --env=HELLOSHARD_TEST_SRC="$CODE" \
        --filesystem="$ROOT/tests:ro" --command=python3 "$APP" "$ROOT/tests/ui_smoke.py"
done

printf '\nFlatpak test passed\n'
