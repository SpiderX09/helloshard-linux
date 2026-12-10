from __future__ import annotations

import os

from helloshard import linuxsettings
from helloshard.settings import default_settings


def _use_config_dir(tmp_path, monkeypatch):
    config_dir = tmp_path / "sniper"
    monkeypatch.setattr(linuxsettings, "CONFIG_DIR", config_dir)
    monkeypatch.setattr(linuxsettings, "_SETTINGS_FILE", config_dir / "settings.json")
    return config_dir


def test_settings_are_saved_and_loaded_for_the_user(tmp_path, monkeypatch):
    config_dir = _use_config_dir(tmp_path, monkeypatch)
    assert linuxsettings.load_linux_settings() is None

    expected = default_settings()
    expected.update(port=9123, fragment=7, no_doh=True, verbose=True)
    assert linuxsettings.save_linux_settings(expected)
    assert linuxsettings.load_linux_settings() == expected
    assert os.stat(config_dir).st_mode & 0o777 == 0o700
    assert os.stat(config_dir / "settings.json").st_mode & 0o777 == 0o600


def test_invalid_edits_keep_the_last_valid_setting(tmp_path, monkeypatch):
    _use_config_dir(tmp_path, monkeypatch)
    assert linuxsettings.save_linux_settings({"port": 9012, "fragment": 5})

    assert linuxsettings.save_linux_settings({"port": None, "fragment": 0})
    saved = linuxsettings.load_linux_settings()
    assert saved["port"] == 9012
    assert saved["fragment"] == 5


def test_invalid_or_missing_json_values_fall_back_to_defaults(tmp_path, monkeypatch):
    _use_config_dir(tmp_path, monkeypatch)
    linuxsettings.CONFIG_DIR.mkdir(mode=0o700)
    linuxsettings._SETTINGS_FILE.write_text(
        '{"port": 99999, "fragment": 4, "verbose": "yes"}', encoding="utf-8")

    saved = linuxsettings.load_linux_settings()
    assert saved["port"] == 8881
    assert saved["fragment"] == 4
    assert saved["verbose"] is False
