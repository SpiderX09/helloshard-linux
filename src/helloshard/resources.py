"""Locate the bundled Linux desktop icon."""
from __future__ import annotations

from pathlib import Path


def _png_icon_path():
    candidate = Path(__file__).resolve().parents[2] / "packaging" / "helloshard.png"
    return str(candidate) if candidate.is_file() else None


ICON_PNG_PATH = _png_icon_path()
