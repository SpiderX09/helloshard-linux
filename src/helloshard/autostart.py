"""Turn the proxy on at login.

Installed from the deb, or run from source, this is a file in the user's XDG
autostart folder. The Flatpak cannot write there; it asks the desktop's
Background portal for a login entry instead. That entry runs
``helloshard --login``, which turns the proxy on if the user asked for that
and otherwise only puts back settings a crash left behind, the job the deb's
system-wide recovery entry does.
"""
from __future__ import annotations

import os
import secrets
from pathlib import Path

from helloshard import APP_ID, in_flatpak
from helloshard.i18n import _

_INSTALLED = Path("/usr/bin/helloshard")
_SOURCE = Path(__file__).resolve().parents[1] / "run_helloshard.py"
_PORTAL = "org.freedesktop.portal.Desktop"
_PORTAL_PATH = "/org/freedesktop/portal/desktop"


def _config():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def _entry():
    return _config() / "autostart" / f"{APP_ID}.desktop"


def _wanted_marker():
    # Inside the Flatpak this folder is the app's own, under ~/.var/app.
    return _config() / "sniper" / "turn-on-at-login"


def _command():
    # The installed copy only counts when it is the one running.
    if str(_SOURCE).startswith("/usr/lib/helloshard-linux/"):
        return str(_INSTALLED)
    return f'/usr/bin/python3 "{_SOURCE}"'


def is_enabled():
    return (_wanted_marker() if in_flatpak() else _entry()).is_file()


def set_enabled(enabled, on_denied=None):
    """Raises OSError if the choice cannot be saved. Flatpak: `on_denied` is
    called if the desktop does not allow a login entry."""
    if in_flatpak():
        marker = _wanted_marker()
        if enabled:
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.touch()
        else:
            marker.unlink(missing_ok=True)
        request_login_entry(on_denied)
        return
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


def request_login_entry(on_denied=None):
    """Flatpak only: ask the desktop to run ``helloshard --login`` at login.

    Returns at once; the desktop may ask the user first. `on_denied(reason)`
    is called if the answer is no, or if there is no portal to ask. Raises
    OSError when there is no desktop session at all.
    """
    if not in_flatpak():
        return
    from gi.repository import Gio, GLib

    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        token = f"helloshard_{secrets.token_hex(4)}"
        sender = bus.get_unique_name()[1:].replace(".", "_")
        handle = f"{_PORTAL_PATH}/request/{sender}/{token}"

        def answered(_bus, _sender, _path, _iface, _signal, params, *_args):
            bus.signal_unsubscribe(subscription)
            response, results = params.unpack()
            if (response != 0 or not results.get("autostart", True)) and on_denied:
                on_denied("not allowed")

        def asked(_bus, result):
            try:
                bus.call_finish(result)
            except GLib.Error as exc:
                bus.signal_unsubscribe(subscription)
                if on_denied:
                    on_denied(exc.message)

        # Subscribe before asking, so the answer cannot arrive unheard.
        subscription = bus.signal_subscribe(
            _PORTAL, "org.freedesktop.portal.Request", "Response", handle, None,
            Gio.DBusSignalFlags.NO_MATCH_RULE, answered)
        bus.call(
            _PORTAL, _PORTAL_PATH, "org.freedesktop.portal.Background",
            "RequestBackground",
            GLib.Variant("(sa{sv})", ("", {
                "handle_token": GLib.Variant("s", token),
                "reason": GLib.Variant("s", _(
                    "Turns the proxy on at login if you chose that, and "
                    "otherwise puts back proxy settings after a crash")),
                "autostart": GLib.Variant("b", True),
                "commandline": GLib.Variant("as", ["helloshard", "--login"]),
                "dbus-activatable": GLib.Variant("b", False),
            })),
            GLib.VariantType("(o)"), Gio.DBusCallFlags.NONE, 30000, None, asked)
    except GLib.Error as exc:
        raise OSError(exc.message) from exc
