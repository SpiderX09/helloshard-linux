"""Locate the bundled Linux desktop icon assets."""
from __future__ import annotations

from pathlib import Path


def _asset_path(name):
    candidate = Path(__file__).resolve().parents[2] / "packaging" / name
    return str(candidate) if candidate.is_file() else None


ICON_PNG_PATH = _asset_path("helloshard.png")
HEADER_ICON_PNG_PATH = _asset_path("helloshard-header.png")
