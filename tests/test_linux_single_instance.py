"""Linux duplicate launches must not race proxy recovery or restoration."""
from __future__ import annotations

import os
import subprocess
import sys

import pytest

_SRC = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))


@pytest.mark.skipif(sys.platform != "linux", reason="uses Linux advisory file locks")
def test_second_process_cannot_acquire_the_active_app_lock(tmp_path):
    env = dict(os.environ, XDG_STATE_HOME=str(tmp_path), PYTHONPATH=_SRC)
    hold_code = (
        "import time; from helloshard.linuxproxy import acquire_app_lock; "
        "print(acquire_app_lock(), flush=True); time.sleep(20)"
    )
    try_code = "from helloshard.linuxproxy import acquire_app_lock; print(acquire_app_lock())"
    first = subprocess.Popen([sys.executable, "-c", hold_code], env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert first.stdout.readline().strip() == "True"
        second = subprocess.run([sys.executable, "-c", try_code], env=env,
                                capture_output=True, text=True, timeout=10)
        assert second.returncode == 0, second.stderr
        assert second.stdout.strip() == "False"
    finally:
        first.terminate()
        first.wait(timeout=10)
