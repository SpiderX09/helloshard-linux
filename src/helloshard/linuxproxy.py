"""Per-user GNOME proxy control for the Linux port.

The adapter uses ``gsettings`` and changes only the current GNOME user. Before
applying HelloShard's localhost proxy it records the exact values it will touch in
XDG_STATE_HOME. Restore is footprint-aware: a key is put back only when it
still contains the value HelloShard applied, so a user's later edit is preserved.

The adapter supports GNOME sessions and deliberately does not modify proxy
settings at import time.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from helloshard import in_flatpak


class UnrecordableProxyValue(ValueError):
    """Raised when the existing GNOME proxy state cannot be safely recorded."""


_VERSION = 1
_ROOT = "org.gnome.system.proxy"


def _resolve_state_dir(value=None, home=None):
    """Use XDG_STATE_HOME only when it is set to an absolute path."""
    if value:
        path = Path(value)
        if path.is_absolute():
            return path
    return (Path.home() if home is None else Path(home)) / ".local/state"


def _state_home():
    if in_flatpak():
        # The Flatpak sees the host's folder (see its manifest) and shares it
        # with the deb, so the two keep one lock and one recovery file and can
        # never run at once.
        # The manifest can only name the default place, ~/.local/state.
        return _resolve_state_dir(None)
    return _resolve_state_dir(os.environ.get("XDG_STATE_HOME"))


_STATE_DIR = _state_home() / "sniper"
_BASELINE = _STATE_DIR / "proxy-restore.json"
_LOCK = _STATE_DIR / "proxy-restore.lock"
_APP_LOCK = _STATE_DIR / "app.lock"
_APP_LOCK_HANDLE = None
_TOUCH = (
    (_ROOT, "mode"),
    (_ROOT, "autoconfig-url"),
    (f"{_ROOT}.http", "enabled"),
    (f"{_ROOT}.http", "host"),
    (f"{_ROOT}.http", "port"),
    (f"{_ROOT}.https", "host"),
    (f"{_ROOT}.https", "port"),
)


def _ensure_gnome():
    if not sys.platform.startswith("linux"):
        raise RuntimeError("The GNOME proxy adapter is available on Linux only.")
    if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        raise RuntimeError("No desktop D-Bus session was found; open HelloShard from your Ubuntu desktop.")
    desktops = os.environ.get("XDG_CURRENT_DESKTOP", "").lower().replace(";", ":").split(":")
    if "gnome" not in desktops:
        raise RuntimeError("This first Linux version supports GNOME desktop sessions only.")
    if not shutil_which("gsettings"):
        raise RuntimeError("gsettings is missing; install the GNOME settings tools.")


def shutil_which(name):
    # Avoid another dependency in the portable Python build.
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        candidate = Path(directory or ".") / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def _get(schema, key):
    result = subprocess.run(
        ["gsettings", "get", schema, key], check=True, timeout=10,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    return result.stdout.strip()


def _set(schema, key, value):
    subprocess.run(
        ["gsettings", "set", schema, key, value], check=True, timeout=10,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )


def _read_baseline():
    try:
        data = json.loads(_BASELINE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"Cannot read HelloShard's GNOME proxy recovery file: {exc}") from exc
    if not isinstance(data, dict) or data.get("version") != _VERSION:
        raise RuntimeError("HelloShard found an unknown GNOME proxy recovery file and left settings untouched.")
    return data


def _write_baseline(data):
    _STATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(_STATE_DIR, 0o700)
    fd, tmp_name = tempfile.mkstemp(prefix=".proxy-restore-", dir=_STATE_DIR)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, _BASELINE)
        dir_fd = os.open(_STATE_DIR, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _sync_state_dir():
    """Persist state-directory entry changes such as removing the baseline."""
    dir_fd = os.open(_STATE_DIR, os.O_RDONLY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


@contextlib.contextmanager
def _state_lock():
    _STATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(_STATE_DIR, 0o700)
    with _LOCK.open("a", encoding="ascii") as handle:
        os.chmod(_LOCK, 0o600)
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def acquire_app_lock():
    """Hold a per-user lock for the process lifetime; reject duplicate apps."""
    global _APP_LOCK_HANDLE
    if _APP_LOCK_HANDLE is not None:
        return True

    _STATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(_STATE_DIR, 0o700)
    handle = _APP_LOCK.open("a", encoding="ascii")
    try:
        os.chmod(_APP_LOCK, 0o600)
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return False
    except OSError:
        handle.close()
        raise

    # Keep the open file description alive for the life of the app. The OS
    # releases the advisory lock automatically after a crash or power loss.
    _APP_LOCK_HANDLE = handle
    return True


def _restore_locked():
    data = _read_baseline()
    if data is None:
        return "already"
    original = data.get("original", {})
    applied = data.get("applied", {})
    if not isinstance(original, dict) or not isinstance(applied, dict):
        raise RuntimeError("HelloShard's GNOME proxy recovery file is incomplete; settings were left untouched.")
    changed = False
    for schema, key in _TOUCH:
        ident = f"{schema}|{key}"
        if ident not in original or ident not in applied:
            raise RuntimeError("HelloShard's GNOME proxy recovery file is incomplete; settings were left untouched.")
        live = _get(schema, key)
        if live == applied[ident]:
            _set(schema, key, original[ident])
            changed = True
    _BASELINE.unlink(missing_ok=True)
    _sync_state_dir()
    return "restored" if changed else "kept"


def proxy_enable(addr):
    """Apply a GNOME manual HTTP proxy after durably recording its baseline."""
    _ensure_gnome()
    with _state_lock():
        if _read_baseline() is not None:
            _restore_locked()
        host, _, port_text = addr.rpartition(":")
        if not host or not port_text.isdigit():
            raise ValueError(f"Invalid local proxy address: {addr}")
        applied = {
            f"{_ROOT}|mode": "'manual'",
            f"{_ROOT}|autoconfig-url": "''",
            f"{_ROOT}.http|enabled": "true",
            f"{_ROOT}.http|host": repr(host),
            f"{_ROOT}.http|port": str(int(port_text)),
            f"{_ROOT}.https|host": repr(host),
            f"{_ROOT}.https|port": str(int(port_text)),
        }
        try:
            original = {f"{schema}|{key}": _get(schema, key) for schema, key in _TOUCH}
        except (OSError, subprocess.SubprocessError) as exc:
            raise UnrecordableProxyValue(f"Could not read all current GNOME proxy settings: {exc}") from exc
        if (original[f"{_ROOT}|mode"] == "'manual'"
                and original[f"{_ROOT}.http|host"] == applied[f"{_ROOT}.http|host"]
                and original[f"{_ROOT}.http|port"] == applied[f"{_ROOT}.http|port"]):
            # Our own address with no recovery file can only be a leftover.
            # Restoring it later would leave GNOME on a dead proxy.
            original[f"{_ROOT}|mode"] = "'none'"
        old_mode = original[f"{_ROOT}|mode"]
        old_autoconfig = original[f"{_ROOT}|autoconfig-url"]
        _write_baseline({
            "version": _VERSION,
            "original": original,
            "applied": applied,
        })
        try:
            # Mode comes first in _TOUCH and is set last here, so apps never see
            # manual mode with somebody else's old host and port.
            for schema, key in reversed(_TOUCH):
                _set(schema, key, applied[f"{schema}|{key}"])
        except (OSError, subprocess.SubprocessError) as exc:
            try:
                _restore_locked()
            except Exception:
                pass
            raise RuntimeError(f"Could not apply the GNOME desktop proxy: {exc}") from exc
        return (old_autoconfig[1:-1]
                if old_mode == "'auto'" and len(old_autoconfig) >= 2 else None)


def proxy_restore():
    """Restore our original values, preserving any keys changed by the user."""
    _ensure_gnome()
    with _state_lock():
        data = _read_baseline()
        if data is None:
            return "already"
        return _restore_locked()


def recover_orphaned_proxy():
    """Restore a baseline left by a previous unclean app exit, if present."""
    _ensure_gnome()
    with _state_lock():
        if _read_baseline() is None:
            return None
        return _restore_locked()
