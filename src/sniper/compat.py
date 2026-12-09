"""Platform compatibility flags and guarded platform imports."""
from __future__ import annotations

try:
    import winreg
    IS_WINDOWS = True
except ImportError:
    winreg = None
    IS_WINDOWS = False

import sys

IS_LINUX = sys.platform.startswith("linux")
