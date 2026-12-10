"""Desktop bootstrap with a per-user single-instance guard."""
from __future__ import annotations

from helloshard.linuxproxy import acquire_app_lock


def main():
    if not acquire_app_lock():
        try:
            import tkinter as tk
            from tkinter import messagebox
            root = tk.Tk()
            root.withdraw()
            messagebox.showinfo(
                "HelloShard is already running",
                "HelloShard is already managing this GNOME session.\n\n"
                "Use the open HelloShard window to control it.",
                parent=root,
            )
            root.destroy()
        except Exception:
            pass
        return

    from helloshard.ui import App
    App().mainloop()
