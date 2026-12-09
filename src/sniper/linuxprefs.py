"""Small per-user Linux preferences that are not proxy recovery state."""
from __future__ import annotations

import json
import os
import tempfile

from sniper.linuxsettings import CONFIG_DIR as _PREF_DIR

_DOH_FILE = _PREF_DIR / "custom-doh.json"


def load_custom_doh_url():
    try:
        data = json.loads(_DOH_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    value = data.get("endpoint", "") if isinstance(data, dict) else ""
    return value if isinstance(value, str) else ""


def save_custom_doh_url(endpoint):
    """Remember the selected endpoint for this Linux user only."""
    if not endpoint:
        _DOH_FILE.unlink(missing_ok=True)
        return
    _PREF_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(_PREF_DIR, 0o700)
    fd, tmp_name = tempfile.mkstemp(prefix=".custom-doh-", dir=_PREF_DIR)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"endpoint": endpoint}, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, _DOH_FILE)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
