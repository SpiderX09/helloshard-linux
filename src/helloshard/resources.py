"""Locate bundled assets."""
from __future__ import annotations

from pathlib import Path

ICON_DIR = Path(__file__).resolve().parents[2] / "packaging"
STYLE_PATH = Path(__file__).resolve().parent / "style.css"
