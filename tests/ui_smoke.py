"""Drive the real window through a session. Needs a display and a D-Bus session:

    dbus-run-session -- xvfb-run -a python3 tests/ui_smoke.py

It uses a temporary home and settings store, so it never touches the proxy
settings of the desktop it runs on.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import traceback

_HOME = tempfile.mkdtemp(prefix="helloshard-smoke-")
for _name in ("CONFIG", "STATE", "DATA", "CACHE"):
    os.environ[f"XDG_{_name}_HOME"] = os.path.join(_HOME, _name.lower())
os.environ.update(GSETTINGS_BACKEND="keyfile", XDG_CURRENT_DESKTOP="GNOME",
                  LANGUAGE=os.environ.get("HELLOSHARD_TEST_LANGUAGE", "en"))
# HELLOSHARD_TEST_SRC tests an installed copy, such as the one in the Flatpak.
sys.path.insert(0, os.environ.get("HELLOSHARD_TEST_SRC")
                or os.path.join(os.path.dirname(__file__), "..", "src"))

import helloshard.ui as ui  # noqa: E402
from helloshard.i18n import _  # noqa: E402
from gi.repository import GLib  # noqa: E402

ui.updates.newer_version = lambda: "9.9.9"
app = ui.HelloShardApp()
failed = True


def mode():
    return subprocess.run(["gsettings", "get", "org.gnome.system.proxy", "mode"],
                          capture_output=True, text=True).stdout.strip()


def free_port():
    with socket.create_server(("127.0.0.1", 0)) as listener:
        return listener.getsockname()[1]


def until(check, seconds=10):
    """Yield to the main loop until check() is true."""
    for _ in range(int(seconds * 10)):
        if check():
            return
        yield 100
    raise AssertionError("timed out")


def banner(window):
    return window.banner.get_title() if window.banner.get_revealed() else ""


def steps():
    yield from until(lambda: app.window is not None)
    w = app.window
    dialogs = w.get_visible_dialog
    yield from until(lambda: dialogs() is not None)
    dialogs().close()
    yield from until(lambda: ui.load_linux_settings()
                     and ui.load_linux_settings()["welcomed"])

    w.set_port.set_value(free_port())
    w.lookup_action("toggle").activate(None)
    yield from until(lambda: w.state == ui.ON)
    assert mode() == "'manual'"
    assert w.running_with.fallback is False, "ordinary DNS must be off by default"

    w.set_frag.set_value(5)
    yield from until(lambda: banner(w) == _("Restart the proxy to use your new settings"))
    w._banner_action()
    yield from until(lambda: w.state == ui.ON and w.running_with.fragment == 5)

    w.set_method.set_selected(ui.shaping.RECORDS)
    assert not w.set_frag.get_visible()
    yield from until(lambda: banner(w) == _("Restart the proxy to use your new settings"))
    w._banner_action()
    yield from until(lambda: w.state == ui.ON
                     and w.running_with.method == ui.shaping.RECORDS)
    assert _("Record split") in w.row_frag.get_subtitle()

    # Find What Works, against a site that every method reaches
    ui.finder.find = lambda name, *a, report=None, **k: [
        (report(r), r)[1] for r in (ui.finder.Attempt(m, f, m == ui.shaping.SPLIT_NAME, 0.2,
                                                   "" if m == ui.shaping.SPLIT_NAME else "reset")
                                 for m, f in ui.finder.candidates(True))]
    w.lookup_action("find-what-works").activate(None)
    yield from until(lambda: dialogs() is not None)
    dialog = dialogs()
    yield 300
    def find_widget(widget, kind, text=None):
        child = widget.get_first_child()
        while child is not None:
            if isinstance(child, kind) and (text is None or getattr(child, "get_label", lambda: None)() == text):
                return child
            found = find_widget(child, kind, text)
            if found is not None:
                return found
            child = child.get_next_sibling()
        return None
    entry = find_widget(dialog, ui.Adw.EntryRow)
    entry.set_text("https://Blocked.example/page")
    entry.emit("entry-activated")
    use = find_widget(dialog, ui.Gtk.Button, _("Use This Method"))
    yield from until(lambda: use.get_visible())
    assert entry.get_text() == "blocked.example"
    use.emit("clicked")
    yield from until(lambda: w.state == ui.ON
                     and w.running_with.method == ui.shaping.SPLIT_NAME)

    w._dns_blocked = True
    w._refresh_banner()
    assert _("Secure DNS cannot be reached, so sites may not load") == banner(w)
    w._dns_blocked = False

    w._check_updates()
    yield from until(lambda: "9.9.9" in banner(w))
    assert banner(w) == (_("HelloShard {version} arrives with your next software updates")
                         if ui.updates.comes_with_system_updates()
                         else _("HelloShard {version} is available")).format(version="9.9.9")

    w.set_login.set_active(True)
    assert ui.autostart.is_enabled()
    w.set_login.set_active(False)
    assert not ui.autostart.is_enabled()

    w._reset_settings()
    assert w.settings["welcomed"] and w.settings["fragment"] == 2
    assert w.settings["method"] == ui.shaping.PIECES
    w._copy_diagnostics()

    w._on_toggle()
    yield from until(lambda: w.state == ui.OFF)
    assert mode() == "'none'"
    w.show_welcome()
    yield 500


def run(step=steps()):
    global failed
    try:
        GLib.timeout_add(next(step), run)
    except StopIteration:
        failed = False
        app.finish()
    except BaseException:
        traceback.print_exc()
        app.finish()
    return GLib.SOURCE_REMOVE


GLib.timeout_add(500, run)
app.run([])
print("interface test", "FAILED" if failed else "passed")
sys.exit(failed)
