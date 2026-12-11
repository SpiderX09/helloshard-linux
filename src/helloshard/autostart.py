"""Turn the proxy on at login, through the user's XDG autostart folder."""
from __future__ import annotations

import os
from pathlib import Path

from helloshard import APP_ID

_INSTALLED = Path("/usr/bin/helloshard")
_SOURCE = Path(__file__).resolve().parents[1] / "run_helloshard.py"


def _entry():
    config = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(config) / "autostart" / f"{APP_ID}.desktop"


def _command():
    # The installed copy only counts when it is the one running.
    if str(_SOURCE).startswith("/usr/lib/helloshard-linux/"):
        return str(_INSTALLED)
    return f'/usr/bin/python3 "{_SOURCE}"'


def is_enabled():
    return _entry().is_file()


def set_enabled(enabled):
    """Raises OSError if the entry cannot be changed."""
    entry = _entry()
    if not enabled:
        entry.unlink(missing_ok=True)
        return
    entry.parent.mkdir(parents=True, exist_ok=True)
    command = _command()
    try_exec = "/usr/bin/python3" if command.startswith("/usr/bin/python3") else command
    entry.write_text(
        "[Desktop Entry]\nType=Application\nName=HelloShard\nIcon=helloshard\n"
        f"Exec={command} --background\nTryExec={try_exec}\n"
        "OnlyShowIn=GNOME;\nTerminal=false\n", encoding="utf-8")
