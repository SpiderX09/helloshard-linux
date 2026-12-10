"""Durability and XDG path behavior for Linux user state."""
from __future__ import annotations

from pathlib import Path

from helloshard import linuxprefs, linuxproxy


def test_state_home_uses_xdg_only_for_absolute_path(tmp_path):
    home = tmp_path / "home"
    assert linuxproxy._resolve_state_dir("/var/tmp/state", home) == Path("/var/tmp/state")
    assert linuxproxy._resolve_state_dir("", home) == home / ".local/state"
    assert linuxproxy._resolve_state_dir("relative/state", home) == home / ".local/state"
    assert linuxproxy._resolve_state_dir(None, home) == home / ".local/state"


def test_custom_doh_save_syncs_directory_after_atomic_replace(tmp_path, monkeypatch):
    directory = tmp_path / "config"
    target = directory / "custom-doh.json"
    monkeypatch.setattr(linuxprefs, "_PREF_DIR", directory)
    monkeypatch.setattr(linuxprefs, "_DOH_FILE", target)

    events = []
    real_fsync = linuxprefs.os.fsync
    real_replace = linuxprefs.os.replace

    def tracked_fsync(fd):
        events.append("fsync")
        return real_fsync(fd)

    def tracked_replace(source, destination):
        events.append("replace")
        return real_replace(source, destination)

    monkeypatch.setattr(linuxprefs.os, "fsync", tracked_fsync)
    monkeypatch.setattr(linuxprefs.os, "replace", tracked_replace)

    linuxprefs.save_custom_doh_url("https://dns.example/dns-query")

    assert linuxprefs.load_custom_doh_url() == "https://dns.example/dns-query"
    assert events == ["fsync", "replace", "fsync"]


def test_proxy_restore_syncs_state_dir_after_removing_baseline(tmp_path, monkeypatch):
    baseline = tmp_path / "proxy-restore.json"
    baseline.touch()
    monkeypatch.setattr(linuxproxy, "_BASELINE", baseline)
    monkeypatch.setattr(linuxproxy, "_STATE_DIR", tmp_path)
    state = {
        "original": {f"{schema}|{key}": "original" for schema, key in linuxproxy._TOUCH},
        "applied": {f"{schema}|{key}": "applied" for schema, key in linuxproxy._TOUCH},
    }
    monkeypatch.setattr(linuxproxy, "_read_baseline", lambda: state)
    monkeypatch.setattr(linuxproxy, "_get", lambda schema, key: "user-changed")
    synced = []
    monkeypatch.setattr(linuxproxy, "_sync_state_dir", lambda: synced.append(True))

    assert linuxproxy._restore_locked() == "kept"
    assert not baseline.exists()
    assert synced == [True]
