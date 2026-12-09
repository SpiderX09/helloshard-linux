"""Atomic, per-user persistence for Linux desktop settings."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile

from sniper.settings import default_settings, sanitize


_CONFIG_HOME = Path(os.environ.get("XDG_CONFIG_HOME") or
                    (Path.home() / ".config"))
CONFIG_DIR = _CONFIG_HOME / "sniper"
_SETTINGS_FILE = CONFIG_DIR / "settings.json"


def load_linux_settings():
    """Return validated saved settings, or None when none are available."""
    try:
        stored = json.loads(_SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(stored, dict):
        return None

    values = default_settings()
    for name in values:
        value = sanitize(name, stored.get(name))
        if value is not None:
            values[name] = value
    return values


def save_linux_settings(settings):
    """Save valid values atomically with user-only file permissions.

    Invalid fields keep their last valid values, just as they do on Windows.
    """
    values = load_linux_settings() or default_settings()
    for name in values:
        value = sanitize(name, settings.get(name))
        if value is not None:
            values[name] = value

    temp_name = None
    try:
        CONFIG_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(CONFIG_DIR, 0o700)
        fd, temp_name = tempfile.mkstemp(prefix=".settings-", dir=CONFIG_DIR)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            os.fchmod(handle.fileno(), 0o600)
            json.dump(values, handle, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, _SETTINGS_FILE)
        dir_fd = os.open(CONFIG_DIR, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except OSError:
        if temp_name:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
        return False
    return True
