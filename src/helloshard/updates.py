"""Find out whether a newer HelloShard has been released.

The only request HelloShard makes for itself. It asks GitHub for the latest
release number, sends nothing about the user, and downloads nothing.
"""
from __future__ import annotations

import json
import re
import urllib.request

from helloshard import REPOSITORY, __version__

RELEASES_URL = f"{REPOSITORY}/releases/latest"
_API_URL = "https://api.github.com/repos/SpiderX09/helloshard-linux/releases/latest"
_MAX_REPLY = 1 << 20


def parse_version(text):
    """(major, minor, patch) from '2.1.0' or 'v2.1.0', or None."""
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", text) if isinstance(text, str) else None
    return tuple(int(part) for part in match.groups()) if match else None


def newer_version(timeout=10):
    """The latest version as text if it is newer than this one, else None.
    Never raises: being offline, or GitHub being blocked, is not a problem."""
    request = urllib.request.Request(_API_URL, headers={
        "Accept": "application/vnd.github+json", "User-Agent": "HelloShard"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            data = json.loads(reply.read(_MAX_REPLY))
        latest = parse_version(data.get("tag_name"))
    except Exception:
        return None
    if latest is None or latest <= parse_version(__version__):
        return None
    return ".".join(str(part) for part in latest)
