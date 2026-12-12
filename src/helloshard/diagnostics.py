"""A problem report that is safe to post in public.

It never contains a site name, an address, or the custom resolver's URL: only
versions, plain settings, and how often each kind of problem happened.
"""
from __future__ import annotations

import os
import platform
from pathlib import Path

from helloshard import __version__, in_flatpak

# (text found in an activity line, the kind of problem it stands for)
_KINDS = (
    ("secure DNS unavailable", "secure DNS unavailable"),
    ("Secure DNS unavailable", "secure DNS unavailable"),
    ("custom DoH endpoint failed", "secure DNS unavailable"),
    ("certificate verification failed", "DNS certificate rejected"),
    ("ublic DNS un", "public DNS unavailable"),
    ("host does not exist", "site does not exist"),
    ("NXDOMAIN", "site does not exist"),
    ("no IPv4/IPv6 address", "site has no address"),
    ("Could not reach", "site unreachable"),
    ("Could not connect", "site unreachable"),
    ("Could not start", "start failed"),
    ("Could not restore", "restore failed"),
    ("stopped unexpectedly", "stopped unexpectedly"),
    ("Connection limit", "connection limit reached"),
    ("No method gets through", "blocked whatever the method"),
)


def classify(text):
    for needle, kind in _KINDS:
        if needle in text:
            return kind
    return "other"


def _distribution():
    # Inside the Flatpak, /etc/os-release describes the runtime, not the system.
    paths = ("/run/host/os-release",) if in_flatpak() else ("/etc/os-release",
                                                            "/usr/lib/os-release")
    for path in paths:
        try:
            with open(path, encoding="utf-8") as release:
                for line in release:
                    key, _sep, value = line.strip().partition("=")
                    if key == "PRETTY_NAME":
                        return value.strip('"\'')
        except OSError:
            continue
    return "unknown"


def _package():
    if in_flatpak():
        from helloshard.updates import from_flathub
        return "Flatpak from Flathub" if from_flathub() else "Flatpak"
    if str(Path(__file__)).startswith("/usr/lib/helloshard-linux/"):
        return "deb"
    return "source"


def report(settings, custom_resolver, running, total, problems, toolkit, remembered=0):
    """`problems` maps each kind to its count. `remembered` is how many sites
    Automatic keeps a method for: the count only, never the sites."""
    def onoff(value):
        return "on" if value else "off"

    lines = [
        f"HelloShard: {__version__} ({_package()})",
        f"System: {_distribution()}",
        f"Desktop: {os.environ.get('XDG_CURRENT_DESKTOP', 'unknown')}"
        f" ({os.environ.get('XDG_SESSION_TYPE', 'unknown')})",
        f"Python: {platform.python_version()}, {toolkit}",
        f"Proxy: {onoff(running)}, {total} connections",
        f"Method: {settings['method']}, piece size {settings['fragment']}",
        f"Remembered sites: {remembered}",
        f"Default port: {'yes' if settings['port'] == 8881 else 'no'}",
        f"Secure DNS: {onoff(not settings['no_doh'])}",
        f"Ordinary DNS as backup: {onoff(settings['dns_fallback'])}",
        f"Custom resolver: {'yes' if custom_resolver else 'no'}",
        "Problems: " + (", ".join(f"{kind} ×{count}" for kind, count
                                  in sorted(problems.items())) or "none"),
    ]
    return "\n".join(lines)
