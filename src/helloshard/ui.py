"""GTK 4 / libadwaita interface for the HelloShard GNOME proxy."""
from __future__ import annotations

import atexit
import errno
import queue
import signal
import threading
import time
from collections import Counter, namedtuple

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango  # noqa: E402

from helloshard import APP_ID, REPOSITORY, __version__  # noqa: E402
from helloshard import autostart, diagnostics, finder, shaping, updates  # noqa: E402
from helloshard.dns import secure_dns_failures, validate_custom_doh_url  # noqa: E402
from helloshard.linuxprefs import load_custom_doh_url, save_custom_doh_url  # noqa: E402
from helloshard.linuxproxy import acquire_app_lock  # noqa: E402
from helloshard.linuxsettings import load_linux_settings, save_linux_settings  # noqa: E402
from helloshard.logformat import friendly_format  # noqa: E402
from helloshard.resources import ICON_DIR, STYLE_PATH  # noqa: E402
from helloshard.server import ProxyServer  # noqa: E402
from helloshard.settings import (  # noqa: E402
    FRAGMENT_MAX, FRAGMENT_MIN, PORT_MAX, PORT_MIN, default_settings,
)

# One tick handles at most this many queued events, and the list keeps only
# the newest entries, so a long or busy session stays responsive.
LOG_DRAIN_PER_TICK = 500
LOG_MAX_ENTRIES = 2000
TICK_MS = 200
UPDATE_CHECK_SECONDS = 24 * 60 * 60
# Failed secure lookups in a row before saying that secure DNS is blocked.
DNS_FAILURES_TO_WARN = 3

# What a session depends on. Verbose logging applies at once instead.
Session = namedtuple("Session", "port fragment method secure url fallback")

OFF, STARTING, ON, STOPPING = "off", "starting", "on", "stopping"

_LEVEL_ICONS = {
    "OK": ("object-select-symbolic", "success"),
    "CONN": ("network-transmit-receive-symbolic", "accent"),
    "WARNING": ("dialog-warning-symbolic", "warning"),
    "ERROR": ("dialog-error-symbolic", "error"),
}
_DEFAULT_ICON = ("dialog-information-symbolic", "dim-label")


def format_uptime(seconds):
    minutes, secs = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes}:{secs:02}"


def describe_start_error(exc, port):
    """A start failure in words that say what to do about it."""
    code = getattr(exc, "errno", None)
    if code == errno.EADDRINUSE:
        return f"Port {port} is already in use. Choose another in Settings."
    if code == errno.EACCES:
        return f"Port {port} is not allowed. Choose one above 1024 in Settings."
    return str(exc)


def _system_proxy_settings():
    """(proxy, http) Gio.Settings, or None where the schemas are missing.
    Gio.Settings aborts the whole process on an unknown schema."""
    source = Gio.SettingsSchemaSource.get_default()
    root = "org.gnome.system.proxy"
    if source is None or source.lookup(root, True) is None:
        return None
    return Gio.Settings.new(root), Gio.Settings.new(f"{root}.http")


class LogEntry(GObject.Object):
    def __init__(self, level, text, count=1):
        super().__init__()
        self.level = level
        self.text = text
        self.count = count
        self.time = time.strftime("%H:%M:%S")


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="HelloShard",
                         default_width=560, default_height=720,
                         width_request=360, height_request=420)
        self.proxy = app.proxy
        self.state = OFF
        self.running_with = None      # settings the current session started with
        self.restore_failed = False
        self._loading = True          # ignore row changes until set up
        self._saving = 0
        self._busy_thread = None
        self._after_stop = None
        self._dns_blocked = False
        self.new_version = None
        self.problems_seen = Counter()

        self.settings = load_linux_settings() or default_settings()
        self.doh_url = load_custom_doh_url()

        self._build()
        self._load_settings_into_rows()
        self._set_state(OFF)

        self._watch_system_proxy()
        GLib.timeout_add(TICK_MS, self._tick)
        GLib.timeout_add_seconds(5, lambda: (self._check_updates(),
                                             GLib.SOURCE_REMOVE)[1])
        GLib.timeout_add_seconds(UPDATE_CHECK_SECONDS,
                                 lambda: (self._check_updates(),
                                          GLib.SOURCE_CONTINUE)[1])
        self.connect("close-request", self._on_close_request)

    # ── Layout ───────────────────────────────────────────────────────────────
    def _build(self):
        self.stack = Adw.ViewStack()
        for name, title, icon, page in (
                ("home", "Home", "go-home-symbolic", self._build_home()),
                ("activity", "Activity", "view-list-symbolic", self._build_activity()),
                ("settings", "Settings", "preferences-system-symbolic", self._build_settings())):
            self.stack.add_titled_with_icon(page, name, title, icon)

        switcher = Adw.ViewSwitcher(stack=self.stack,
                                    policy=Adw.ViewSwitcherPolicy.WIDE)
        narrow_title = Adw.WindowTitle(title="HelloShard")
        header = Adw.HeaderBar(title_widget=switcher)
        menu = Gio.Menu()
        menu.append("Keep Running in Background", "win.hide")
        menu.append("About HelloShard", "app.about")
        menu.append("Quit", "app.quit")
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", primary=True,
                                       menu_model=menu, tooltip_text="Main Menu"))

        self.banner = Adw.Banner()
        self.banner.connect("button-clicked", lambda *_: self._banner_action())
        self._banner_action = lambda: None

        bottom = Adw.ViewSwitcherBar(stack=self.stack)
        view = Adw.ToolbarView(content=self.stack)
        view.add_top_bar(header)
        view.add_top_bar(self.banner)
        view.add_bottom_bar(bottom)
        self.toasts = Adw.ToastOverlay(child=view)
        self.set_content(self.toasts)

        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 520sp"))
        narrow.connect("apply", lambda *_: (header.set_title_widget(narrow_title),
                                            bottom.set_reveal(True)))
        narrow.connect("unapply", lambda *_: (header.set_title_widget(switcher),
                                              bottom.set_reveal(False)))
        self.add_breakpoint(narrow)

        for name, handler in (("toggle", self._on_toggle), ("find", self._on_find),
                              ("find-what-works", self.find_what_works),
                              ("hide", lambda: self.set_visible(False))):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", lambda _a, _p, h=handler: h())
            self.add_action(action)
        page = Gio.SimpleAction.new("page", GLib.VariantType.new("s"))
        page.connect("activate",
                     lambda _a, p: self.stack.set_visible_child_name(p.get_string()))
        self.add_action(page)

    def _build_home(self):
        self.power_icon = Gtk.Image(icon_name="system-shutdown-symbolic")
        self.power_spinner = Gtk.Spinner(width_request=48, height_request=48,
                                         halign=Gtk.Align.CENTER,
                                         valign=Gtk.Align.CENTER)
        self.power_stack = Gtk.Stack()
        self.power_stack.add_named(self.power_icon, "icon")
        self.power_stack.add_named(self.power_spinner, "busy")
        self.power = Gtk.Button(child=self.power_stack, halign=Gtk.Align.CENTER,
                                action_name="win.toggle", margin_top=32,
                                margin_bottom=32, css_classes=["power"])

        self.status_title = Gtk.Label(css_classes=["title-1"])
        self.status_text = Gtk.Label(css_classes=["dim-label"], wrap=True,
                                     justify=Gtk.Justification.CENTER)
        hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        hero.append(self.power)
        hero.append(self.status_title)
        hero.append(self.status_text)

        stats = Gtk.Box(spacing=12, homogeneous=True, margin_top=6)
        self.stat_uptime = self._stat(stats, "Uptime")
        self.stat_active = self._stat(stats, "Open now")
        self.stat_total = self._stat(stats, "Connections")
        self.stats = Gtk.Revealer(child=stats,
                                  transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN)

        details = Adw.PreferencesGroup()
        self.row_address = Adw.ActionRow(title="Proxy address",
                                         css_classes=["property"])
        copy = Gtk.Button(icon_name="edit-copy-symbolic", valign=Gtk.Align.CENTER,
                          tooltip_text="Copy Address", css_classes=["flat"])
        copy.connect("clicked", self._copy_address)
        self.row_address.add_suffix(copy)
        self.row_dns = self._link_row("DNS")
        self.row_frag = self._link_row("Method")
        for row in (self.row_address, self.row_dns, self.row_frag):
            details.add(row)

        find = Gtk.Button(label="Site Still Blocked?", halign=Gtk.Align.CENTER,
                          action_name="win.find-what-works", css_classes=["pill"])

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24,
                      margin_top=12, margin_bottom=24, margin_start=16, margin_end=16)
        for child in (hero, self.stats, details, find):
            box.append(child)
        return Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                  child=Adw.Clamp(child=box, maximum_size=480))

    @staticmethod
    def _stat(parent, caption):
        value = Gtk.Label(css_classes=["title-2", "numeric"])
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2,
                       css_classes=["card", "stat"])
        card.append(value)
        card.append(Gtk.Label(label=caption, css_classes=["caption", "dim-label"]))
        parent.append(card)
        return value

    @staticmethod
    def _link_row(title):
        row = Adw.ActionRow(title=title, css_classes=["property"], activatable=True,
                            action_name="win.page",
                            action_target=GLib.Variant.new_string("settings"))
        row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        return row

    def _build_activity(self):
        self.log = Gio.ListStore(item_type=LogEntry)      # newest first
        self.log_filter = Gtk.CustomFilter.new(self._log_matches)
        self.log_view = Gtk.FilterListModel(model=self.log, filter=self.log_filter)
        self.log_view.connect("items-changed", lambda *_: self._update_log_page())

        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._setup_log_row)
        factory.connect("bind", self._bind_log_row)
        listing = Gtk.ListView(model=Gtk.NoSelection(model=self.log_view),
                               factory=factory, show_separators=True,
                               css_classes=["card"])
        listing.update_property([Gtk.AccessibleProperty.LABEL], ["Activity log"])

        self.search = Gtk.SearchEntry(placeholder_text="Search activity", hexpand=True)
        self.search.connect("search-changed", lambda *_: self._refilter())
        self.problems = Gtk.ToggleButton(icon_name="dialog-warning-symbolic",
                                         tooltip_text="Show Only Problems")
        self.problems.connect("toggled", lambda *_: self._refilter())
        copy = Gtk.Button(icon_name="edit-copy-symbolic", tooltip_text="Copy Log")
        copy.connect("clicked", self._copy_log)
        clear = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Clear Log")
        clear.connect("clicked", lambda *_: self.log.remove_all())
        tools = Gtk.Box(spacing=6)
        for widget in (self.search, self.problems, copy, clear):
            tools.append(widget)

        self.log_empty = Adw.StatusPage(icon_name="view-list-symbolic", vexpand=True)
        self.log_pages = Gtk.Stack(vexpand=True)
        self.log_pages.add_named(self.log_empty, "empty")
        self.log_pages.add_named(
            Gtk.ScrolledWindow(child=listing, hscrollbar_policy=Gtk.PolicyType.NEVER),
            "list")
        self._update_log_page()

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=12,
                      margin_bottom=16, margin_start=16, margin_end=16)
        box.append(tools)
        box.append(self.log_pages)
        return Adw.Clamp(child=box, maximum_size=760)

    def _build_settings(self):
        page = Adw.PreferencesPage()

        group = Adw.PreferencesGroup(title="Connection")
        finding = Adw.ActionRow(title="Find what works", activatable=True,
                                action_name="win.find-what-works",
                                subtitle="Test a blocked site with every method")
        finding.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        self.set_method = Adw.ComboRow(
            title="Method", model=Gtk.StringList.new([t for t, _ in shaping.METHODS]))
        self.set_frag = Adw.SpinRow.new_with_range(FRAGMENT_MIN, FRAGMENT_MAX, 1)
        self.set_frag.set_title("Piece size")
        self.set_frag.set_subtitle("Bytes per piece. Smaller is harder to read, "
                                   "larger is faster")
        group.add(finding)
        group.add(self.set_method)
        self.set_port = Adw.SpinRow.new_with_range(PORT_MIN, PORT_MAX, 1)
        self.set_port.set_title("Port")
        self.set_port.set_subtitle("Change only if another app already uses it")
        group.add(self.set_frag)
        group.add(self.set_port)
        page.add(group)

        group = Adw.PreferencesGroup(
            title="DNS",
            description="Secure DNS encrypts site lookups, so your network cannot "
                        "read or alter them.")
        self.set_doh = Adw.SwitchRow(title="Secure DNS",
                                     subtitle="Look up sites over HTTPS")
        self.set_url = Adw.EntryRow(title="Custom resolver URL (optional)",
                                    input_purpose=Gtk.InputPurpose.URL)
        self.url_note = Gtk.Label(xalign=0, wrap=True, margin_top=8, margin_start=12,
                                  css_classes=["caption", "dim-label"])
        self.set_fallback = Adw.SwitchRow(
            title="Allow ordinary DNS as a backup",
            subtitle="If secure DNS fails, sites still load, but your network "
                     "can read and alter lookups")
        group.add(self.set_doh)
        group.add(self.set_fallback)
        group.add(self.set_url)
        group.add(self.url_note)
        page.add(group)

        group = Adw.PreferencesGroup(title="App")
        self.set_login = self._login_row()
        self.set_updates = self._updates_row()
        group.add(self.set_login)
        group.add(self.set_updates)
        page.add(group)

        group = Adw.PreferencesGroup(title="Troubleshooting")
        self.set_verbose = Adw.SwitchRow(
            title="Detailed activity",
            subtitle="Show every internal event in the activity log")
        group.add(self.set_verbose)
        copy = Gtk.Button(icon_name="edit-copy-symbolic", valign=Gtk.Align.CENTER,
                          tooltip_text="Copy Diagnostics", css_classes=["flat"])
        copy.connect("clicked", self._copy_diagnostics)
        report = Adw.ActionRow(title="Copy diagnostics", activatable_widget=copy,
                               subtitle="Details for a bug report, without any "
                                        "sites you visited")
        report.add_suffix(copy)
        group.add(report)
        page.add(group)

        group = Adw.PreferencesGroup()
        reset = Gtk.Button(label="Reset to Defaults", halign=Gtk.Align.CENTER,
                           css_classes=["pill"])
        reset.connect("clicked", lambda *_: self._reset_settings())
        group.add(reset)
        page.add(group)

        for row, prop in ((self.set_method, "selected"), (self.set_frag, "value"), (self.set_port, "value"),
                          (self.set_doh, "active"), (self.set_verbose, "active"),
                          (self.set_fallback, "active"),
                          (self.set_updates, "active"), (self.set_url, "text")):
            row.connect(f"notify::{prop}", lambda *_: self._settings_edited())
        return page

    def _login_row(self):
        row = Adw.SwitchRow(title="Turn on at login", active=autostart.is_enabled(),
                            subtitle="Starts the proxy in the background")
        row.connect("notify::active", self._login_changed)
        return row

    @staticmethod
    def _updates_row():
        return Adw.SwitchRow(title="Check for updates",
                             subtitle="Asks GitHub once a day for the latest version")

    def _login_changed(self, row, *_):
        try:
            autostart.set_enabled(row.get_active())
        except OSError as exc:
            self._toast(f"Could not change this: {exc}")

    def show_welcome(self):
        """Once, before anything else. Nothing is turned on by itself."""
        page = Adw.StatusPage(icon_name="helloshard", title="Welcome to HelloShard",
                              description="Opens sites that your network blocks by "
                                          "name, with one button.")
        group = Adw.PreferencesGroup()
        for icon, title, subtitle in (
                ("security-high-symbolic", "Private lookups",
                 "Site lookups are encrypted. If that gets blocked, sites stop "
                 "loading unless you allow ordinary DNS in Settings."),
                ("dialog-information-symbolic", "Not a VPN",
                 "It does not hide your IP address, and some filters will still "
                 "block you.")):
            row = Adw.ActionRow(title=title, subtitle=subtitle)
            row.add_prefix(Gtk.Image(icon_name=icon))
            group.add(row)
        login = self._login_row()
        login.bind_property("active", self.set_login, "active",
                            GObject.BindingFlags.DEFAULT)
        check = self._updates_row()
        check.set_active(self.set_updates.get_active())
        check.bind_property("active", self.set_updates, "active",
                            GObject.BindingFlags.DEFAULT)
        group.add(login)
        group.add(check)
        begin = Gtk.Button(label="Get Started", halign=Gtk.Align.CENTER,
                           css_classes=["pill", "suggested-action"])
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        box.append(group)
        box.append(begin)
        page.set_child(box)
        page.add_css_class("compact")
        dialog = Adw.Dialog(title="Welcome", child=page, content_width=460,
                            content_height=600, default_widget=begin)
        begin.connect("clicked", lambda *_: dialog.close())

        def closed(*_):
            self.settings["welcomed"] = True
            self._save_settings()

        dialog.connect("closed", closed)
        dialog.present(self)

    # ── Find What Works ──────────────────────────────────────────────────────
    _PROBLEMS = {
        finder.DNS: "Address not found", finder.UNREACHABLE: "Could not connect", finder.RESET: "Blocked",
        finder.INTERCEPTED: "Answered by someone else", finder.TIMEOUT: "No answer",
        finder.TLS: "Did not work",
    }

    def find_what_works(self):
        site = Adw.EntryRow(title="Blocked site, for example example.org",
                            input_purpose=Gtk.InputPurpose.URL,
                            show_apply_button=False)
        test = Gtk.Button(label="Test", valign=Gtk.Align.CENTER,
                          css_classes=["suggested-action"])
        site.add_suffix(test)
        ask = Adw.PreferencesGroup(
            description="HelloShard connects to the site with each method, the way "
                        "your browser would, and finds one that gets through. It "
                        "uses your DNS settings and takes a few seconds.")
        ask.add(site)
        results = Adw.PreferencesGroup(title="Methods", visible=False)
        outcome_icon = Gtk.Image(pixel_size=32, valign=Gtk.Align.START)
        outcome_title = Gtk.Label(xalign=0, wrap=True, css_classes=["title-4"])
        outcome_text = Gtk.Label(xalign=0, wrap=True)
        use = Gtk.Button(label="Use This Method", halign=Gtk.Align.START,
                         visible=False, margin_top=6,
                         css_classes=["pill", "suggested-action"])
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
        for child in (outcome_title, outcome_text, use):
            words.append(child)
        outcome = Gtk.Box(spacing=14, visible=False, css_classes=["card"])
        for side in ("top", "bottom", "start", "end"):
            getattr(outcome, f"set_margin_{side}")(0)
        inner = Gtk.Box(spacing=14, margin_top=14, margin_bottom=14,
                        margin_start=14, margin_end=14, hexpand=True)
        inner.append(outcome_icon)
        inner.append(words)
        outcome.append(inner)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18,
                      margin_top=12, margin_bottom=24, margin_start=18, margin_end=18)
        for child in (ask, outcome, results):
            box.append(child)
        view = Adw.ToolbarView(content=Gtk.ScrolledWindow(
            child=box, hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True))
        view.add_top_bar(Adw.HeaderBar())
        dialog = Adw.Dialog(title="Find What Works", child=view, content_width=480,
                            content_height=640, focus_widget=site)
        state = {"open": True, "rows": {}, "search": 0}
        dialog.connect("closed", lambda *_: state.update(open=False))

        def show_attempt(search, result):
            if not state["open"] or search != state["search"]:
                return
            row, icon = state["rows"][(result.method, result.frag)]
            icon.set_visible(False)
            mark = Gtk.Image(icon_name="object-select-symbolic" if result.ok
                             else "window-close-symbolic",
                             css_classes=["success" if result.ok else "dim-label"])
            row.add_suffix(mark)
            row.set_subtitle(f"Worked in {result.seconds:.1f} s" if result.ok
                             else self._PROBLEMS.get(result.problem, "Did not work"))

        def finished(search, name, attempts, error):
            if not state["open"] or search != state["search"]:
                return
            test.set_sensitive(True)
            site.set_sensitive(True)
            use.set_visible(False)
            if error is not None:
                results.set_visible(False)
                title, text = (f"Could not look up {name}",
                               "Check that you are online. Secure DNS may be blocked "
                               "on this network: see the DNS settings.")
            else:
                kind, best = finder.verdict(attempts)
                title, text = {
                    "not-blocked": (f"{name} is not blocked here",
                                    "It opens even without HelloShard. If your browser "
                                    "still cannot open it, restart the browser."),
                    "dns": ("HelloShard already gets through",
                            f"Your network’s DNS sends {name} to a blocked server, "
                            "or to none. HelloShard’s secure DNS finds one that "
                            "works, so no splitting is needed. Keep the proxy on, "
                            "and restart your browser if the site still does not "
                            "open."),
                    "ip-blocked": ("The site’s address is blocked",
                                   "HelloShard only helps with filters that read site "
                                   "names. A VPN may get through."),
                    "intercepted": ("Your network answers for this site",
                                    "Something other than the real site replied, so "
                                    "there is no way through with HelloShard."),
                    "no-luck": ("Nothing got through",
                                "This network’s filter reads the site name however it "
                                "is split."),
                    "found": ("Found a way through", ""),
                }[kind]
                if kind == "found":
                    current = shaping.key(self.settings["method"],
                                          self.settings["fragment"])
                    if any(a.ok and shaping.key(a.method, a.frag) == current
                           for a in attempts[1:]):
                        text = "Your current method already gets through. Restart " \
                               "your browser if the site still does not open."
                    else:
                        text = f"Switch to “{best.label}” to open {name}."
                        use.set_visible(True)
                        state["best"] = best
            good = error is None and kind in ("found", "not-blocked", "dns")
            outcome_title.set_label(title)
            outcome_text.set_label(text)
            outcome_text.set_visible(bool(text))
            outcome_icon.set_from_icon_name("object-select-symbolic" if good
                                            else "dialog-warning-symbolic")
            for css in ("success", "warning"):
                outcome_icon.remove_css_class(css)
            outcome_icon.add_css_class("success" if good else "warning")
            outcome.set_visible(True)

        def run_test(*_):
            name = finder.clean_site(site.get_text())
            if name is None:
                site.add_css_class("error")
                self._toast("Enter a site name, such as example.org")
                return
            site.remove_css_class("error")
            site.set_text(name)
            state["search"] += 1
            search = state["search"]
            test.set_sensitive(False)
            site.set_sensitive(False)
            outcome.set_visible(False)
            for row, _icon in state["rows"].values():
                results.remove(row)
            state["rows"].clear()
            session = self._session_settings()
            for method, frag in finder.candidates(session.secure):
                row = Adw.ActionRow(title=finder.label(method, frag, session.secure),
                                    subtitle="Testing…")
                spinner = Gtk.Spinner(spinning=True)
                row.add_suffix(spinner)
                results.add(row)
                state["rows"][(method, frag)] = (row, spinner)
            results.set_visible(True)

            def work():
                try:
                    attempts = finder.find(
                        name, session.secure, session.url, session.fallback,
                        report=lambda a: GLib.idle_add(show_attempt, search, a))
                except OSError as exc:
                    return None, exc
                return attempts, None

            def body():
                attempts, error = work()
                GLib.idle_add(finished, search, name, attempts, error)

            threading.Thread(target=body, daemon=True).start()

        def apply(*_):
            best = state["best"]
            self.settings = {**self.settings, "method": best.method}
            if best.method in shaping.USES_PIECE_SIZE:
                self.settings["fragment"] = best.frag
            self._load_settings_into_rows()
            self._settings_edited()
            dialog.close()
            if self.state == ON:
                self._restart()
                self._toast(f"Now using “{best.label}”")
            else:
                self._toast(f"“{best.label}” is used when you turn the proxy on")

        test.connect("clicked", run_test)
        site.connect("entry-activated", run_test)
        use.connect("clicked", apply)
        dialog.present(self)

    # ── Settings ─────────────────────────────────────────────────────────────
    def _load_settings_into_rows(self):
        self._loading = True
        self.set_port.set_value(self.settings["port"])
        self.set_frag.set_value(self.settings["fragment"])
        self.set_method.set_selected(self.settings["method"])
        self.set_doh.set_active(not self.settings["no_doh"])
        self.set_verbose.set_active(self.settings["verbose"])
        self.set_fallback.set_active(self.settings["dns_fallback"])
        self.set_updates.set_active(self.settings["check_updates"])
        self.set_url.set_text(self.doh_url)
        self._loading = False
        self._refresh_settings_ui()

    def _settings_edited(self):
        if self._loading:
            return
        self.settings = {
            **self.settings,
            "port": int(self.set_port.get_value()),
            "fragment": int(self.set_frag.get_value()),
            "method": self.set_method.get_selected(),
            "no_doh": not self.set_doh.get_active(),
            "verbose": self.set_verbose.get_active(),
            "dns_fallback": self.set_fallback.get_active(),
            "check_updates": self.set_updates.get_active(),
        }
        self.doh_url = self.set_url.get_text().strip()
        self._refresh_settings_ui()
        if self._saving:
            GLib.source_remove(self._saving)
        self._saving = GLib.timeout_add(400, self._save_settings)

    def _save_settings(self, quiet=False):
        if self._saving:
            GLib.source_remove(self._saving)
            self._saving = 0
        ok = save_linux_settings(self.settings)
        # A half-typed URL is never stored; the last good one is kept.
        if self._url_error() is None:
            try:
                save_custom_doh_url(self.doh_url)
            except OSError:
                ok = False
        if not ok and not quiet:
            self._toast("Could not save your settings")
        return GLib.SOURCE_REMOVE

    def _reset_settings(self):
        before = self.settings, self.doh_url
        self.settings, self.doh_url = {**default_settings(), "welcomed": True}, ""
        self._load_settings_into_rows()
        self._settings_edited()
        toast = Adw.Toast(title="Settings reset", button_label="Undo")
        toast.connect("button-clicked", lambda *_: self._undo_reset(*before))
        self.toasts.add_toast(toast)

    def _undo_reset(self, settings, doh_url):
        self.settings, self.doh_url = settings, doh_url
        self._load_settings_into_rows()
        self._settings_edited()

    def _url_error(self):
        try:
            validate_custom_doh_url(self.doh_url)
        except ValueError as exc:
            return str(exc)
        return None

    def _session_settings(self):
        """The settings a session depends on; verbose applies immediately."""
        secure = not self.settings["no_doh"]
        return Session(self.settings["port"], self.settings["fragment"],
                       self.settings["method"], secure,
                       self.doh_url if secure else "",
                       secure and not self.doh_url and self.settings["dns_fallback"])

    def _refresh_settings_ui(self):
        secure = not self.settings["no_doh"]
        error = self._url_error() if secure else None
        self.set_url.set_sensitive(secure)
        self.set_fallback.set_sensitive(secure and not self.doh_url)
        method = self.settings["method"]
        self.set_frag.set_visible(method in shaping.USES_PIECE_SIZE)
        self.set_method.set_subtitle(shaping.METHODS[method][1])
        for widget in (self.set_url, self.url_note):
            (widget.add_css_class if error else widget.remove_css_class)("error")
        (self.url_note.remove_css_class if error
         else self.url_note.add_css_class)("dim-label")
        self.url_note.set_label(
            error or "Leave blank to use the built-in secure DNS servers.")

        port, frag, method, secure, url, fallback = (self.running_with
                                                     or self._session_settings())
        self.row_address.set_subtitle(f"127.0.0.1:{port}")
        self.row_frag.set_subtitle(shaping.describe(method, frag))
        self.row_dns.set_subtitle(
            "System DNS" if not secure
            else f"Secure, {url.split('/')[2] if url.count('/') >= 2 else 'custom'}" if url
            else "Secure, ordinary DNS as backup" if fallback else "Secure")
        self._refresh_banner()

    # ── Session state ────────────────────────────────────────────────────────
    def _set_state(self, state):
        self.state = state
        busy = state in (STARTING, STOPPING)
        self.lookup_action("toggle").set_enabled(not busy)
        self.lookup_action("hide").set_enabled(state == ON)
        self.power_stack.set_visible_child_name("busy" if busy else "icon")
        self.power_spinner.set_spinning(busy)
        (self.power.add_css_class if state == ON
         else self.power.remove_css_class)("on")
        label = "Stop Proxy" if state == ON else "Start Proxy"
        self.power.update_property([Gtk.AccessibleProperty.LABEL], [label])
        title, text = {
            OFF: ("Proxy is off", "Apps connect directly. Press the button to start."),
            STARTING: ("Starting…", "Pointing GNOME at HelloShard"),
            ON: ("Proxy is on", "Apps that use the system proxy go through HelloShard"),
            STOPPING: ("Stopping…", "Restoring your proxy settings"),
        }[state]
        self.status_title.set_label(title)
        self.status_text.set_label(text)
        self.stats.set_reveal_child(state == ON)
        self._update_stats()
        self._refresh_settings_ui()

    def _on_toggle(self):
        if self.state == OFF:
            self.start()
        elif self.state == ON:
            self.stop()

    def start(self):
        # Commit a number still being typed into a spin row.
        self.set_port.update()
        self.set_frag.update()
        port, frag, method, secure, url, fallback = wanted = self._session_settings()
        if url and self._url_error():
            self.stack.set_visible_child_name("settings")
            self.set_url.grab_focus()
            self._toast("Fix the custom resolver URL first")
            return
        self._save_settings()
        self._set_state(STARTING)

        def work():
            try:
                self.proxy.start(port, frag, secure, doh_url=url,
                                 fallback=fallback, method=method)
            except Exception as exc:
                return exc
            return None

        self._run(work, lambda error: self._started(error, wanted))

    def _started(self, error, wanted):
        if error is not None:
            message = describe_start_error(error, wanted[0])
            self._log("ERROR", f"Could not start: {message}")
            self._set_state(OFF)
            self.present()        # it may have been starting in the background
            self._toast(message, seconds=8)
            return
        self.running_with = wanted
        self.restore_failed = False
        self._set_state(ON)

    def stop(self, then=None):
        """End the session, then call `then(ok)`."""
        self._after_stop = then
        self._set_state(STOPPING)

        def work():
            try:
                self.proxy.stop()
            except Exception as exc:
                return exc
            return None

        self._run(work, self._stopped)

    def _stopped(self, error=None):
        self.running_with = None
        self.restore_failed = error is not None
        if error is not None:
            self._log("ERROR", f"Could not restore proxy settings: {error}")
        self._set_state(OFF)
        then, self._after_stop = self._after_stop, None
        if then is not None:
            then(error is None)

    def _restart(self):
        self.stop(then=lambda ok: self.start() if ok else None)

    def _run(self, work, done):
        """Run blocking work off the UI thread, then done(result) on it."""
        def body():
            result = work()
            GLib.idle_add(lambda: (done(result), GLib.SOURCE_REMOVE)[1])
        self._busy_thread = threading.Thread(target=body, daemon=True)
        self._busy_thread.start()

    # ── Banner ───────────────────────────────────────────────────────────────
    def _refresh_banner(self):
        banner = None
        if self.state == OFF and self.restore_failed:
            banner = ("Your proxy settings could not be restored, so apps may be "
                      "offline", "Try Again", self.stop)
        elif self.state == ON and self._proxy_taken_over():
            banner = ("The system proxy was changed outside HelloShard, so apps "
                      "are not using it", "Use HelloShard", self._restart)
        elif (self.state == ON and self.running_with != self._session_settings()
              and not (self.doh_url and not self.settings["no_doh"]
                       and self._url_error())):
            banner = ("Restart the proxy to use your new settings", "Restart",
                      self._restart)
        elif (self.state == ON and self._dns_blocked
              and not self.running_with.fallback):
            banner = ("Secure DNS cannot be reached, so sites may not load",
                      "DNS Settings",
                      lambda: self.stack.set_visible_child_name("settings"))
        elif self.new_version and updates.comes_with_system_updates():
            banner = (f"HelloShard {self.new_version} arrives with your next "
                      "software updates", "What’s New", self._open_releases)
        elif self.new_version:
            banner = (f"HelloShard {self.new_version} is available", "Download",
                      self._open_releases)
        if banner is None:
            self.banner.set_revealed(False)
            return
        title, button, self._banner_action = banner
        self.banner.set_title(title)
        self.banner.set_button_label(button)
        self.banner.set_revealed(True)

    def _check_updates(self):
        if not (self.settings["check_updates"] and self.settings["welcomed"]):
            return

        def found(version):
            self.new_version = version
            self._refresh_banner()

        self._run(updates.newer_version, found)

    def _open_releases(self):
        Gtk.UriLauncher.new(updates.RELEASES_URL).launch(self, None, None)

    def _watch_dns(self):
        blocked = secure_dns_failures() >= DNS_FAILURES_TO_WARN
        if blocked != self._dns_blocked:
            self._dns_blocked = blocked
            self._refresh_banner()

    def _watch_system_proxy(self):
        self._system_proxy = _system_proxy_settings()
        for settings in self._system_proxy or ():
            settings.connect("changed", lambda *_: self._refresh_banner())

    def _proxy_taken_over(self):
        if not self._system_proxy:
            return False
        root, http = self._system_proxy
        return (root.get_string("mode") != "manual"
                or http.get_string("host") != "127.0.0.1"
                or http.get_int("port") != self.proxy.port)

    # ── Periodic update ──────────────────────────────────────────────────────
    def _tick(self):
        try:
            # The accept loop can fail and end the session on its own thread;
            # this is where the window learns of it.
            if self.proxy.take_unexpected_stop() and self.state == ON:
                self._stopped()
                note = Gio.Notification.new("HelloShard stopped unexpectedly")
                note.set_body("Your previous proxy settings were restored.")
                self.get_application().send_notification("stopped", note)
            self._drain_log()
            self._update_stats()
            self._watch_dns()
        except Exception as exc:
            print(f"helloshard: {exc!r}")
        return GLib.SOURCE_CONTINUE

    def _update_stats(self):
        if self.state != ON:
            return
        active, total = self.proxy.connections
        self.stat_uptime.set_label(
            format_uptime(time.monotonic() - (self.proxy.started_at or time.monotonic())))
        self.stat_active.set_label(str(active))
        self.stat_total.set_label(f"{total:,}")

    # ── Activity log ─────────────────────────────────────────────────────────
    def _drain_log(self):
        fresh = []
        for _ in range(LOG_DRAIN_PER_TICK):
            try:
                level, msg = self.proxy.log_q.get_nowait()
            except queue.Empty:
                break
            entry = ((level, msg) if self.settings["verbose"]
                     else friendly_format(level, msg))
            if entry is not None:
                fresh.append(entry)
        if fresh:
            self._add_entries(fresh)

    def _log(self, level, text):
        self._drain_log()          # keep events in the order they happened
        self._add_entries([(level, text)])

    def _add_entries(self, entries):
        """Add (level, text) pairs, oldest first. Repeats become one counted
        entry, since browsers open many connections to the same site."""
        newest = self.log.get_item(0)
        replace = 0
        added = []
        for level, text in entries:
            if level in ("WARNING", "ERROR"):
                self.problems_seen[diagnostics.classify(text)] += 1
            last = added[-1] if added else newest
            if last is not None and (last.level, last.text) == (level, text):
                merged = LogEntry(level, text, last.count + 1)
                if added:
                    added[-1] = merged
                else:
                    added.append(merged)
                    replace = 1
            else:
                added.append(LogEntry(level, text))
        self.log.splice(0, replace, added[::-1])
        excess = self.log.get_n_items() - LOG_MAX_ENTRIES
        if excess > 0:
            self.log.splice(LOG_MAX_ENTRIES, excess, [])

    def _log_matches(self, entry):
        if self.problems.get_active() and entry.level not in ("WARNING", "ERROR"):
            return False
        return self.search.get_text().strip().lower() in entry.text.lower()

    def _refilter(self):
        self.log_filter.changed(Gtk.FilterChange.DIFFERENT)
        self._update_log_page()

    def _update_log_page(self):
        if not hasattr(self, "log_pages"):
            return
        if self.log_view.get_n_items():
            self.log_pages.set_visible_child_name("list")
            return
        filtered = self.log.get_n_items() > 0
        self.log_empty.set_title("No Matches" if filtered else "No Activity Yet")
        self.log_empty.set_description(
            "Try a different search or filter" if filtered
            else "Connections appear here while the proxy is on")
        self.log_pages.set_visible_child_name("empty")

    @staticmethod
    def _setup_log_row(_factory, item):
        row = Gtk.Box(spacing=12, css_classes=["log-row"])
        row.icon = Gtk.Image(valign=Gtk.Align.START, margin_top=2)
        row.text = Gtk.Label(xalign=0, hexpand=True, wrap=True, selectable=True,
                             wrap_mode=Pango.WrapMode.WORD_CHAR)
        row.count = Gtk.Label(css_classes=["caption", "dim-label", "numeric"])
        row.time = Gtk.Label(valign=Gtk.Align.START, margin_top=2,
                             css_classes=["caption", "dim-label", "numeric"])
        for widget in (row.icon, row.text, row.count, row.time):
            row.append(widget)
        item.set_child(row)
        item.set_activatable(False)
        item.set_focusable(False)

    @staticmethod
    def _bind_log_row(_factory, item):
        row, entry = item.get_child(), item.get_item()
        icon, style = _LEVEL_ICONS.get(entry.level, _DEFAULT_ICON)
        row.icon.set_from_icon_name(icon)
        row.icon.set_css_classes([style])
        row.text.set_label(entry.text.removeprefix("→").strip())
        row.count.set_label(f"×{entry.count}" if entry.count > 1 else "")
        row.time.set_label(entry.time)

    # ── Small actions ────────────────────────────────────────────────────────
    def _toast(self, text, seconds=4):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text),
                                        timeout=seconds))

    def _copy_address(self, *_):
        self.get_clipboard().set(self.row_address.get_subtitle())
        self._toast("Address copied")

    def _copy_log(self, *_):
        entries = [self.log_view.get_item(i)
                   for i in range(self.log_view.get_n_items() - 1, -1, -1)]
        self.get_clipboard().set("\n".join(
            f"{e.time}  {e.level:<7}  {e.text}"
            + (f"  (×{e.count})" if e.count > 1 else "") for e in entries))
        self._toast("Log copied")

    def _copy_diagnostics(self, *_):
        toolkit = (f"GTK {Gtk.get_major_version()}.{Gtk.get_minor_version()}, "
                   f"libadwaita {Adw.VERSION_S}")
        self.get_clipboard().set(diagnostics.report(
            self.settings, bool(self.doh_url), self.state == ON,
            self.proxy.connections[1], self.problems_seen, toolkit))
        self._toast("Diagnostics copied")

    def _on_find(self):
        self.stack.set_visible_child_name("activity")
        self.search.grab_focus()

    # ── Closing ──────────────────────────────────────────────────────────────
    def _on_close_request(self, *_):
        if self.state == OFF:
            self.get_application().finish()
        elif self.state == ON:
            dialog = Adw.AlertDialog(
                heading="Stop the proxy and quit?",
                body="HelloShard can also keep running without a window. "
                     "Open it again to get back here.")
            dialog.add_response("cancel", "_Cancel")
            dialog.add_response("hide", "_Keep Running")
            dialog.add_response("stop", "_Stop and Quit")
            dialog.set_response_appearance("stop", Adw.ResponseAppearance.DESTRUCTIVE)
            dialog.set_default_response("hide")
            dialog.set_close_response("cancel")
            dialog.connect("response", self._on_close_response)
            dialog.present(self)
        return True

    def _on_close_response(self, _dialog, response):
        if response == "hide":
            self.set_visible(False)
        elif response == "stop":
            self.quit_cleanly()

    def quit_cleanly(self):
        if self.state in (STARTING, STOPPING):
            return                # finishing that first; ask again in a moment
        if self.state == ON:
            # If the settings could not be restored, stay open and say so.
            self.stop(then=lambda ok: self.get_application().finish() if ok
                      else self.present())
        else:
            self.get_application().finish()


class HelloShardApp(Adw.Application):
    def __init__(self, background=False):
        super().__init__(application_id=APP_ID)
        self._background = background      # first activation only
        GLib.set_application_name("HelloShard")
        self.window = None
        self.proxy = None
        self.connect("startup", self._on_startup)
        self.connect("activate", self._on_activate)

    def _on_startup(self, _app):
        Gtk.Window.set_default_icon_name("helloshard")
        display = Gdk.Display.get_default()
        Gtk.IconTheme.get_for_display(display).add_search_path(str(ICON_DIR))
        provider = Gtk.CssProvider()
        provider.load_from_path(str(STYLE_PATH))
        Gtk.StyleContext.add_provider_for_display(
            display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        for name, handler, keys in (("quit", self._on_quit, ["<Control>q"]),
                                    ("about", self._on_about, [])):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", handler)
            self.add_action(action)
            self.set_accels_for_action(f"app.{name}", keys)
        self.set_accels_for_action("win.toggle", ["<Control>p"])
        self.set_accels_for_action("win.find", ["<Control>f"])
        self.set_accels_for_action("win.find-what-works", ["<Control>t"])
        self.set_accels_for_action("window.close", ["<Control>w"])
        for index, page in enumerate(("home", "activity", "settings"), start=1):
            self.set_accels_for_action(f"win.page::{page}", [f"<Alt>{index}"])

    def _on_activate(self, _app):
        if self.window is None:
            # GTK already keeps this app single. The lock also covers an older
            # HelloShard still running during an upgrade.
            try:
                locked = self._wait_for_lock()
                problem = ("An older HelloShard is still running. Close it, then "
                           "open this one again.")
            except OSError as exc:
                locked, problem = False, f"HelloShard cannot use its data folder: {exc}"
            if not locked:
                self._show_blocked(problem)
                return
            self.proxy = ProxyServer()
            self.proxy.recover()
            atexit.register(self._stop_now)
            # Logging out or shutting down ends the app with one of these.
            # Without cleanup GNOME would keep pointing at a dead proxy and
            # leave the user offline at the next login.
            for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
                GLib.unix_signal_add(GLib.PRIORITY_HIGH, sig, self._on_signal)
            self.window = Window(self)
            if self._background:
                self.window.start()
                return
        self.window.present()
        if not self.window.settings["welcomed"]:
            self.window.settings["welcomed"] = True      # show it only once
            self.window.show_welcome()

    @staticmethod
    def _wait_for_lock(seconds=3):
        # The login recovery task may hold the lock for a moment.
        deadline = time.monotonic() + seconds
        while not acquire_app_lock():
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.1)
        return True

    def _show_blocked(self, problem):
        window = Adw.ApplicationWindow(application=self, title="HelloShard",
                                       default_width=420, default_height=340)
        button = Gtk.Button(label="Close", halign=Gtk.Align.CENTER,
                            css_classes=["pill", "suggested-action"])
        button.connect("clicked", lambda *_: window.close())
        view = Adw.ToolbarView(content=Adw.StatusPage(
            icon_name="helloshard", title="HelloShard Can’t Open",
            description=GLib.markup_escape_text(problem), child=button))
        view.add_top_bar(Adw.HeaderBar())
        window.set_content(view)
        window.present()

    def _on_quit(self, *_):
        if self.window is not None:
            self.window.quit_cleanly()
        else:
            self.quit()

    def _on_signal(self):
        self._stop_now()
        self.finish()
        return GLib.SOURCE_REMOVE

    def _stop_now(self):
        """Last chance to restore the proxy. Does nothing once restored."""
        try:
            if self.proxy is not None:
                self.proxy.stop()
        except Exception:
            pass

    def finish(self):
        if self.window is not None:
            self.window._save_settings(quiet=True)
        self._stop_now()
        self.quit()

    def _on_about(self, *_):
        Adw.AboutDialog(
            application_name="HelloShard", application_icon="helloshard",
            developer_name="SpiderX09", version=__version__,
            website=REPOSITORY,
            issue_url=f"{REPOSITORY}/issues/new/choose",
            license_type=Gtk.License.MIT_X11,
            developers=["SpiderX09"],
            comments="Splits TLS handshakes into small pieces so connections get "
                     "past filters that read website names. Not a VPN: it does not "
                     "hide your IP address.\n\nBuilt on Reuzola’s SNIper.",
        ).present(self.window)
