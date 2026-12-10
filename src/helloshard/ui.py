"""Tk desktop interface for the HelloShard GNOME proxy."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk, scrolledtext
import threading
import time
import queue
import atexit

from helloshard.resources import HEADER_ICON_PNG_PATH, ICON_PNG_PATH
from helloshard.server import ProxyServer
from helloshard.linuxproxy import UnrecordableProxyValue
from helloshard.logformat import friendly_format
from helloshard.settings import (
    PORT_MIN, PORT_MAX, FRAGMENT_MIN, FRAGMENT_MAX,
    default_settings,
)
from helloshard.linuxprefs import load_custom_doh_url, save_custom_doh_url
from helloshard.linuxsettings import load_linux_settings, save_linux_settings


# Refined dark palette — slightly cooler base, more contrast between layers.
C = {
    "bg":         "#0e1116",
    "surface":    "#161b22",
    "surface2":   "#1c232c",
    "border":     "#262d36",
    "border_hi":  "#3a4350",
    "accent":     "#5b8dee",
    "accent_hov": "#7aa3f5",
    "ok":         "#3ecf8e",
    "ok_hov":     "#52d99c",
    "danger":     "#e05c5c",
    "danger_hov": "#eb7575",
    "warn":       "#e0a84a",
    "text":       "#e6e8ee",
    "text_dim":   "#a8aebb",
    "muted":      "#6c7383",
    "entry_bg":   "#0b0e13",
}

FONT_UI    = ("Ubuntu", 10)
FONT_UI_B  = ("Ubuntu", 10, "bold")
FONT_TITLE = ("Ubuntu", 14, "bold")
FONT_SUB   = ("Ubuntu", 9)
FONT_TINY  = ("Ubuntu", 8)
FONT_MONO  = ("monospace", 9)
FONT_LOG   = ("monospace", 9)

# Activity log limits. HelloShard must stay responsive during long sessions. One poll handles at most this many queued messages (the rest
# wait for the next tick), and the panel keeps only the newest lines.
_LOG_DRAIN_PER_TICK = 500
_LOG_MAX_LINES      = 2000


TOOLTIPS = {
    "port": (
        "Port the proxy listens on.\n\n"
        "Default: 8881. Change only if another application is already using this port.\n"
        "If you get a 'port already in use' error, try 8882 or any free port above 1024."
    ),
    "fragment": (
        "Size of each TCP fragment sent during TLS handshake (bytes).\n\n"
        "Default: 2. Smaller = harder for DPI to reassemble the SNI.\n"
        "If connections are refused or reset, try 1.\n"
        "If performance is slow on non-blocked sites, try 4 or 8."
    ),
    "secure_dns": (
        "Send DNS lookups through DNS-over-HTTPS.\n\n"
        "When enabled with no custom URL, HelloShard tries its built-in secure DNS\n"
        "resolvers, then public DNS if those endpoints cannot be reached.\n"
        "Turn it off to use the DNS resolver configured by your system."
    ),
    "doh_url": (
        "Optional custom DNS-over-HTTPS endpoint. Leave blank to use HelloShard's "
        "automatic resolver list.\n\n"
        "Example: https://dns.nextdns.io/your-profile-id. When set, HelloShard uses "
        "only this endpoint; it will not fall back to Cloudflare, public UDP/TCP "
        "DNS, or the system resolver. The endpoint hostname is resolved through "
        "the system resolver to establish the HTTPS connection. The URL is "
        "saved in your user configuration."
    ),
    "verbose": (
        "Show all internal events including DEBUG messages and per-fragment notices.\n\n"
        "Default: off. The log stays concise and user-friendly.\n"
        "Enable when troubleshooting a specific issue — output becomes very detailed."
    ),
}


class Tooltip:
    def __init__(self, widget, text):
        self.widget = widget
        self.text   = text
        self.tw     = None
        widget.bind("<Enter>", self._show)
        widget.bind("<Leave>", self._hide)

    def _show(self, _=None):
        if self.tw is not None and self.tw.winfo_exists():
            return
        x = self.widget.winfo_rootx() + 22
        y = self.widget.winfo_rooty() + 22
        x = min(x, self.widget.winfo_screenwidth() - 360)
        y = min(y, self.widget.winfo_screenheight() - 140)
        self.tw = tk.Toplevel(self.widget)
        self.tw.wm_overrideredirect(True)
        self.tw.wm_geometry(f"+{x}+{y}")
        self.tw.configure(bg=C["border_hi"])
        inner = tk.Frame(self.tw, bg=C["surface2"], padx=12, pady=10)
        inner.pack(padx=1, pady=1)
        tk.Label(inner, text=self.text, justify="left", font=FONT_SUB,
                 bg=C["surface2"], fg=C["text"], wraplength=340).pack()

    def _hide(self, _=None):
        if self.tw:
            self.tw.destroy(); self.tw = None


class HoverButton(tk.Button):
    """tk.Button with a flat look and a colour-shift hover effect."""
    def __init__(self, master, *, bg, fg, hover_bg, **kw):
        super().__init__(master,
                         bg=bg, fg=fg,
                         activebackground=hover_bg, activeforeground=fg,
                         relief="flat", bd=0, cursor="hand2", **kw)
        self._bg, self._hover = bg, hover_bg
        self.bind("<Enter>", lambda _e: self.config(bg=self._hover))
        self.bind("<Leave>", lambda _e: self.config(bg=self._bg))

    def set_bg(self, bg, hover):
        self._bg, self._hover = bg, hover
        self.config(bg=bg, activebackground=hover)


def _apply_window_icon(win):
    """Give the Tk window the bundled icon."""
    if not ICON_PNG_PATH:
        return
    try:
        icon = tk.PhotoImage(file=ICON_PNG_PATH)
        win.iconphoto(True, icon)
        win._helloshard_icon = icon
    except Exception:
        pass


class App(tk.Tk):
    def __init__(self):
        super().__init__(className="HelloShard")
        try:
            self.tk.call("tk", "appname", "helloshard")
        except tk.TclError:
            pass
        self.title("HelloShard")
        _apply_window_icon(self)   # title bar, Alt-Tab and taskbar icon
        self.configure(bg=C["bg"])

        self._init_style()

        self.proxy = ProxyServer()
        # Self-heal before any new session: if a prior force-kill / power-loss
        # / shutdown left the system proxy pointed at a dead HelloShard, restore
        # the genuine baseline now. Merely opening the app is enough; clicking
        # Start is not required. Any recovery line queued here surfaces once
        # _poll_log() starts draining the queue below.
        self.proxy.recover()
        self._build()
        self._linux_autosave_after = None
        for var in (self._port_var, self._frag_var, self._doh_var,
                    self._verbose_var, self._doh_url_var):
            var.trace_add("write", self._schedule_linux_settings_save)

        # Clamp the window to the screen. On small displays (1366×768 and
        # below), especially at >100% DPI scaling, the default 760×640 plus
        # window chrome can spill off-screen. Never request more than the
        # screen can show, and lower the minimum size to match so it cannot
        # override the clamp.
        # Measure each additional settings row as its tallest widget plus
        # 4px padding above and below,
        # because they scale with DPI; widgets know their requested size as
        # soon as they exist, so this still runs before the window first shows.
        added_rows = [w.master for w in self._rows[4:]]
        extra = sum(max(c.winfo_reqheight() for c in row.winfo_children()) + 8
                    for row in added_rows)
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        win_w = min(760, sw - 60)
        win_h = min(640 + extra, sh - 100)
        self.minsize(min(640, win_w), min(540 + extra, win_h))
        self.geometry(f"{win_w}x{win_h}")
        self.resizable(True, True)

        self._poll_log()
        # Announce saved settings after any proxy-recovery message.
        if self._stored_settings is not None:
            self._append_friendly("INFO", "Loaded your saved settings.")

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        atexit.register(self._ensure_stop)

    # ── ttk styling ──────────────────────────────────────────────────────────
    def _init_style(self):
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure(".",
                        background=C["bg"], foreground=C["text"],
                        fieldbackground=C["entry_bg"], font=FONT_UI)

        # Entry — flat with a subtle bottom-line accent on focus.
        style.configure("Modern.TEntry",
                        fieldbackground=C["entry_bg"],
                        foreground=C["text"],
                        insertcolor=C["text"],
                        bordercolor=C["border"],
                        lightcolor=C["border"],
                        darkcolor=C["border"],
                        relief="flat", padding=6)
        style.map("Modern.TEntry",
                  bordercolor=[("focus", C["accent"])],
                  lightcolor=[("focus", C["accent"])],
                  darkcolor=[("focus", C["accent"])])

        # Checkbutton — blends with bg, accent on indicator.
        style.configure("Modern.TCheckbutton",
                        background=C["bg"], foreground=C["text"],
                        focuscolor=C["bg"], padding=2)
        style.map("Modern.TCheckbutton",
                  background=[("active", C["bg"])],
                  foreground=[("active", C["accent_hov"])])

        # Vertical scrollbar for the log.
        style.configure("Modern.Vertical.TScrollbar",
                        background=C["surface"],
                        troughcolor=C["bg"],
                        bordercolor=C["bg"],
                        arrowcolor=C["text_dim"],
                        gripcount=0, relief="flat")
        style.map("Modern.Vertical.TScrollbar",
                  background=[("active", C["surface2"])])

    # ── Layout ───────────────────────────────────────────────────────────────
    def _build(self):
        # Root grid:
        #   row 0  header
        #   row 1  separator
        #   row 2  settings
        #   row 3  separator
        #   row 4  action bar (start/stop, minimize, status)
        #   row 5  log header
        #   row 6  log  (expands)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(6, weight=1)

        # ── Header ──────────────────────────────────────────────────────────
        hdr = tk.Frame(self, bg=C["surface"])
        hdr.grid(row=0, column=0, sticky="ew")
        hdr.grid_columnconfigure(0, weight=1)
        inner_h = tk.Frame(hdr, bg=C["surface"])
        inner_h.grid(row=0, column=0, padx=22, pady=(14, 12), sticky="w")
        if HEADER_ICON_PNG_PATH:
            try:
                self._header_icon = tk.PhotoImage(file=HEADER_ICON_PNG_PATH)
                tk.Label(inner_h, image=self._header_icon, bg=C["surface"]
                         ).grid(row=0, column=0, rowspan=2, padx=(0, 12), sticky="w")
            except tk.TclError:
                self._header_icon = None
        title_block = tk.Frame(inner_h, bg=C["surface"])
        title_block.grid(row=0, column=1, sticky="w")
        tk.Label(title_block, text="HelloShard",
                 font=FONT_TITLE, bg=C["surface"], fg=C["text"]
                 ).grid(row=0, column=0, sticky="w")
        tk.Label(title_block,
                 text="A small GNOME proxy that fragments TLS handshakes",
                 font=FONT_SUB, bg=C["surface"], fg=C["muted"]
                 ).grid(row=1, column=0, sticky="w", pady=(2, 0))

        tk.Frame(self, bg=C["border"], height=1).grid(row=1, column=0, sticky="ew")

        # ── Settings card ───────────────────────────────────────────────────
        panel = tk.Frame(self, bg=C["bg"])
        panel.grid(row=2, column=0, sticky="ew", padx=22, pady=(18, 10))
        panel.grid_columnconfigure(1, weight=1)

        tk.Label(panel, text="SETTINGS", font=FONT_UI_B,
                 bg=C["bg"], fg=C["muted"]
                 ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))

        # Start from the user's saved settings when available, otherwise use
        # defaults. A settings problem must never prevent the window opening.
        try:
            stored = load_linux_settings()
        except Exception:
            stored = None
        initial = stored if stored is not None else default_settings()

        self._port_var     = tk.IntVar(value=initial["port"])
        self._frag_var     = tk.IntVar(value=initial["fragment"])
        self._doh_var      = tk.BooleanVar(value=not initial["no_doh"])
        self._verbose_var  = tk.BooleanVar(value=initial["verbose"])
        self._doh_url_var  = tk.StringVar(value=load_custom_doh_url())
        self._stored_settings = stored

        # Start disables every setting row while a session runs.
        cfg = [
            ("port",        "Port",               self._port_var,     "int"),
            ("fragment",    "Fragment size",      self._frag_var,     "int"),
            ("secure_dns",  "Use secure DNS (DoH)", self._doh_var,     "bool"),
            ("verbose",     "Verbose logging",    self._verbose_var,  "bool"),
        ]
        cfg.append(("doh_url", "Custom DoH URL", self._doh_url_var, "str"))
        self._rows = []
        for i, (key, label, var, kind) in enumerate(cfg, start=1):
            row = tk.Frame(panel, bg=C["bg"])
            row.grid(row=i, column=0, columnspan=3, sticky="ew", pady=4)
            row.grid_columnconfigure(2, weight=1)

            info = tk.Label(row, text="?", font=FONT_TINY,
                            bg=C["border"], fg=C["text_dim"],
                            width=2, cursor="question_arrow",
                            relief="flat", padx=4, pady=2)
            info.grid(row=0, column=0, padx=(0, 10))
            Tooltip(info, TOOLTIPS[key])

            tk.Label(row, text=label, font=FONT_UI,
                     bg=C["bg"], fg=C["text"], anchor="w"
                     ).grid(row=0, column=1, sticky="w")

            if kind in ("int", "str"):
                ent = ttk.Entry(row, textvariable=var,
                                width=10 if kind == "int" else 46,
                                style="Modern.TEntry", font=FONT_UI)
                ent.grid(row=0, column=2,
                         sticky="w" if kind == "int" else "ew")
                self._rows.append(ent)
            else:
                chk = ttk.Checkbutton(row, variable=var,
                                      style="Modern.TCheckbutton")
                chk.grid(row=0, column=2, sticky="w")
                self._rows.append(chk)

        tk.Frame(self, bg=C["border"], height=1
                 ).grid(row=3, column=0, sticky="ew", padx=22)

        # ── Action bar (Start/Stop, Minimize, status pill) ──────────────────
        actions = tk.Frame(self, bg=C["bg"])
        actions.grid(row=4, column=0, sticky="ew")
        actions.grid_columnconfigure(0, weight=1)

        bar = tk.Frame(actions, bg=C["bg"], pady=16)
        bar.grid(row=0, column=0)

        self._btn = HoverButton(
            bar, text="Start proxy",
            bg=C["ok"], fg=C["bg"], hover_bg=C["ok_hov"],
            font=FONT_UI_B, padx=30, pady=10,
            command=self._toggle,
        )
        self._btn.grid(row=0, column=0, padx=(0, 10))

        self._minimize_btn = HoverButton(
            bar, text="Minimize",
            bg=C["surface2"], fg=C["text_dim"], hover_bg=C["border"],
            font=FONT_UI, padx=16, pady=10,
            command=self.iconify,
        )
        self._minimize_btn.grid(row=0, column=1, padx=(0, 14))

        # Status pill: dot + label, side by side.
        status_wrap = tk.Frame(bar, bg=C["bg"])
        status_wrap.grid(row=0, column=2, padx=(6, 0))
        self._status_dot = tk.Label(status_wrap, text="●",
                                    font=("Ubuntu", 13),
                                    bg=C["bg"], fg=C["danger"])
        self._status_dot.grid(row=0, column=0, padx=(0, 6))
        self._status_text = tk.Label(status_wrap, text="Stopped",
                                     font=FONT_UI,
                                     bg=C["bg"], fg=C["text_dim"])
        self._status_text.grid(row=0, column=1)

        # ── Log header ──────────────────────────────────────────────────────
        log_hdr = tk.Frame(self, bg=C["bg"])
        log_hdr.grid(row=5, column=0, sticky="ew", padx=22, pady=(2, 6))
        log_hdr.grid_columnconfigure(1, weight=1)
        tk.Label(log_hdr, text="ACTIVITY", font=FONT_UI_B,
                 bg=C["bg"], fg=C["muted"]
                 ).grid(row=0, column=0, sticky="w")
        HoverButton(log_hdr, text="Clear",
                    bg=C["surface2"], fg=C["text_dim"], hover_bg=C["border"],
                    font=FONT_SUB, padx=12, pady=4,
                    command=self._clear_log
                    ).grid(row=0, column=2, sticky="e")

        # ── Log area (expands) ──────────────────────────────────────────────
        log_wrap = tk.Frame(self, bg=C["border"])
        log_wrap.grid(row=6, column=0, sticky="nsew", padx=22, pady=(0, 18))
        log_wrap.grid_rowconfigure(0, weight=1)
        log_wrap.grid_columnconfigure(0, weight=1)

        self._log = scrolledtext.ScrolledText(
            log_wrap,
            font=FONT_LOG,
            bg=C["surface"], fg=C["text"],
            insertbackground=C["text"],
            relief="flat", bd=0,
            state="disabled", wrap="word",
            padx=12, pady=10,
        )
        self._log.grid(row=0, column=0, sticky="nsew", padx=1, pady=1)

        # Tag colours — used by both modes.
        self._log.tag_config("ts",      foreground=C["muted"])
        self._log.tag_config("INFO",    foreground=C["text"])
        self._log.tag_config("OK",      foreground=C["ok"])
        self._log.tag_config("CONN",    foreground=C["accent"])
        self._log.tag_config("WARNING", foreground=C["warn"])
        self._log.tag_config("ERROR",   foreground=C["danger"])
        self._log.tag_config("DEBUG",   foreground=C["muted"])
        self._log.tag_config("level",   foreground=C["text_dim"])

    # ── Toggle proxy ─────────────────────────────────────────────────────────
    def _toggle(self):
        # A session counts even if its accept thread has died: Stop is what
        # ends it and restores the proxy. Starting instead would fail to bind.
        if self.proxy.has_session:
            self._btn.config(state="disabled")
            threading.Thread(target=self._do_stop, daemon=True).start()
        else:
            self._start()

    def _start(self):
        try:
            port = int(self._port_var.get())
            frag = int(self._frag_var.get())
        except (tk.TclError, ValueError):
            self._append_friendly("ERROR", "Port and fragment size must be integers.")
            return
        if not (PORT_MIN <= port <= PORT_MAX):
            self._append_friendly(
                "ERROR", f"Port must be between {PORT_MIN} and {PORT_MAX}.")
            return
        if not (FRAGMENT_MIN <= frag <= FRAGMENT_MAX):
            self._append_friendly(
                "ERROR",
                f"Fragment size must be between {FRAGMENT_MIN} and {FRAGMENT_MAX}.")
            return

        doh_url = self._doh_url_var.get().strip()
        if doh_url and not self._doh_var.get():
            self._append_friendly(
                "ERROR", "Turn on secure DNS to use the custom DoH endpoint.")
            return

        # Save now rather than only on exit, so the values survive even if
        # HelloShard is force-killed while running.
        self._save_settings()

        try:
            self.proxy.start(port, frag, self._doh_var.get(),
                             doh_url=doh_url)
        except ValueError as e:
            self._append_friendly("ERROR", str(e))
            return
        except (OSError, UnrecordableProxyValue) as e:
            self._append_friendly("ERROR", f"Could not start proxy: {e}")
            return
        except Exception as e:
            self._append_friendly("ERROR", f"Unexpected error starting proxy: {e}")
            return

        for w in self._rows:
            w.config(state="disabled")
        self._btn.config(text="Stop proxy")
        self._btn.set_bg(C["danger"], C["danger_hov"])
        self._status_dot.config(fg=C["ok"])
        self._status_text.config(text="Running", fg=C["ok"])

    def _do_stop(self):
        try:
            self.proxy.stop()
        except Exception as e:
            self.proxy.log_q.put(("ERROR", f"Error during stop: {e}"))
        self.after(0, self._after_stop)

    def _after_stop(self):
        for w in self._rows:
            w.config(state="normal")
        self._btn.config(text="Start proxy", state="normal")
        self._btn.set_bg(C["ok"], C["ok_hov"])
        self._status_dot.config(fg=C["danger"])
        self._status_text.config(text="Stopped", fg=C["text_dim"])

    # ── Saved settings ───────────────────────────────────────────────────────
    def _screen_settings(self):
        """The settings as shown on screen, keyed like default_settings().

        A number field that does not hold an integer right now (text typed
        into Port, say) is None, so that field
        keeps its previously stored value. OverflowError is caught too: Tk
        reads "inf" as a float that int() cannot convert.
        """
        values = {}
        for name, var in (("port",     self._port_var),
                          ("fragment", self._frag_var),
                          ("secure_dns", self._doh_var),
                          ("verbose",  self._verbose_var)):
            try:
                values[name] = var.get()
            except (tk.TclError, ValueError, OverflowError):
                values[name] = None
        if values.get("secure_dns") is not None:
            values["no_doh"] = not values.pop("secure_dns")
        else:
            values.pop("secure_dns", None)
        return values

    def _save_settings(self, quiet=False):
        """Store the on-screen settings for the next launch. A failure shows
        one WARNING line in the log, or nothing when quiet (on exit, where the
        log is about to disappear and nothing may hold up shutdown)."""
        try:
            ok = save_linux_settings(self._screen_settings())
            try:
                save_custom_doh_url(self._doh_url_var.get().strip())
            except OSError:
                if not quiet:
                    self._append_friendly(
                        "WARNING", "Could not save the custom DNS endpoint.")
        except Exception:
            ok = False
        if not ok and not quiet:
            self._append_friendly("WARNING", "Could not save your settings.")

    def _schedule_linux_settings_save(self, *_args):
        """Debounce edits so Linux settings persist shortly after changes."""
        if self.proxy.has_session:
            return
        if self._linux_autosave_after is not None:
            try:
                self.after_cancel(self._linux_autosave_after)
            except tk.TclError:
                pass
        self._linux_autosave_after = self.after(400, self._autosave_linux_settings)

    def _autosave_linux_settings(self):
        self._linux_autosave_after = None
        self._save_settings(quiet=True)

    # ── Log helpers ──────────────────────────────────────────────────────────
    def _poll_log(self):
        try:
            # The accept loop died and failed safe on its own thread; this is
            # where the UI learns of it and shows the session as stopped.
            if self.proxy.take_unexpected_stop():
                self._after_stop()
            verbose = self._verbose_var.get()
            for _ in range(_LOG_DRAIN_PER_TICK):
                try:
                    level, msg = self.proxy.log_q.get_nowait()
                except queue.Empty:
                    break
                if verbose:
                    self._append_raw(level, msg)
                else:
                    formatted = friendly_format(level, msg)
                    if formatted is not None:
                        self._append_friendly(*formatted)
            self._trim_log()
        finally:
            # Keep polling even if one tick failed: this loop is also how an
            # unexpected stop reaches the UI.
            self.after(120, self._poll_log)

    def _trim_log(self):
        """Keep only the newest _LOG_MAX_LINES lines in the log panel."""
        # Every entry ends with a newline, so "end-1c" sits on the empty line
        # after the last entry: its line number is the line count plus one.
        lines = int(self._log.index("end-1c").split(".")[0]) - 1
        excess = lines - _LOG_MAX_LINES
        if excess > 0:
            self._log.config(state="normal")
            self._log.delete("1.0", f"{excess + 1}.0")
            self._log.config(state="disabled")

    def _append_raw(self, level, msg):
        ts = time.strftime("%H:%M:%S")
        self._log.config(state="normal")
        self._log.insert("end", f"{ts}  ", "ts")
        tag = level if level in ("INFO", "WARNING", "ERROR", "DEBUG") else "INFO"
        self._log.insert("end", f"{level:<7}  ", "level")
        self._log.insert("end", f"{msg}\n", tag)
        self._log.see("end")
        self._log.config(state="disabled")

    def _append_friendly(self, level, msg):
        ts = time.strftime("%H:%M:%S")
        self._log.config(state="normal")
        self._log.insert("end", f"{ts}   ", "ts")
        tag = level if level in self._log.tag_names() else "INFO"
        self._log.insert("end", f"{msg}\n", tag)
        self._log.see("end")
        self._log.config(state="disabled")

    def _clear_log(self):
        self._log.config(state="normal")
        self._log.delete("1.0", "end")
        self._log.config(state="disabled")

    # ── Shutdown ─────────────────────────────────────────────────────────────
    def _ensure_stop(self):
        # Last chance at interpreter exit. Restore whatever the UI or the
        # server believe: stop() is idempotent and a no-op without a record.
        try:
            self.proxy.stop()
        except Exception:
            pass

    def _on_close(self):
        # Save while the window exists; a storage problem must not delay exit.
        if self._linux_autosave_after is not None:
            try:
                self.after_cancel(self._linux_autosave_after)
            except tk.TclError:
                pass
            self._linux_autosave_after = None
        self._save_settings(quiet=True)
        if self.proxy.has_session:
            self._btn.config(state="disabled")
            threading.Thread(target=self._shutdown_and_close, daemon=True).start()
        else:
            # No session, yet still restore: it is cheap, and it covers a
            # record a failed earlier restore left behind.
            try:
                self.proxy.stop()
            except Exception:
                pass
            self.destroy()

    def _shutdown_and_close(self):
        try:
            self.proxy.stop()
        except Exception:
            pass
        self.after(0, self._final_destroy)

    def _final_destroy(self):
        self.destroy()
