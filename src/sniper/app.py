"""Desktop bootstrap with a per-user single-instance guard."""
from __future__ import annotations

from sniper.linuxproxy import acquire_app_lock


def main():
    if not acquire_app_lock():
        try:
            import tkinter as tk
            from tkinter import messagebox
            root = tk.Tk()
            root.withdraw()
            messagebox.showinfo(
                "SNIper is already running",
                "SNIper is already managing this GNOME session.\n\n"
                "Use the open SNIper window to control it.",
                parent=root,
            )
            root.destroy()
        except Exception:
            pass
        return

    from sniper.ui import App
    App().mainloop()
