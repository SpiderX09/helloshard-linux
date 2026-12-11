"""The Flatpak's own code paths, checked outside the sandbox."""
from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ElementTree

import pytest

import helloshard
from helloshard import app, autostart, diagnostics, linuxproxy
from helloshard.settings import default_settings

_ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


@pytest.fixture
def flatpak(monkeypatch, tmp_path):
    """Pretend to be inside the sandbox, with the app's own config folder."""
    for module in (autostart, diagnostics, linuxproxy):
        monkeypatch.setattr(module, "in_flatpak", lambda: True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    asked = []
    monkeypatch.setattr(autostart, "request_login_entry",
                        lambda on_denied=None: asked.append(on_denied))
    return asked


def test_turn_on_at_login_is_a_choice_saved_inside_the_sandbox(flatpak, tmp_path):
    assert not autostart.is_enabled()
    autostart.set_enabled(True)
    assert autostart.is_enabled()
    assert not (tmp_path / "config" / "autostart").exists()    # the portal's job
    autostart.set_enabled(False)
    assert not autostart.is_enabled()
    # Asked both times: the one login entry also recovers after a crash.
    assert len(flatpak) == 2


@pytest.mark.parametrize("wanted, expected", [(True, "background"), (False, "recover")])
def test_the_login_entry_turns_on_or_only_recovers(flatpak, monkeypatch, wanted, expected):
    autostart.set_enabled(wanted)
    ran = []
    monkeypatch.setattr(app, "_recover", lambda: ran.append("recover") or 0)

    class FakeApp:
        def __init__(self, background=False):
            ran.append("background" if background else "window")

        def run(self, _argv):
            return 0

    import helloshard.ui as ui
    monkeypatch.setattr(ui, "HelloShardApp", FakeApp)
    assert app.main(["--login"]) == 0
    assert ran == [expected]


def test_outside_the_sandbox_nothing_asks_a_portal(monkeypatch):
    monkeypatch.setattr(autostart, "in_flatpak", lambda: False)
    assert autostart.request_login_entry() is None


def test_the_sandbox_keeps_state_in_the_hosts_folder(flatpak, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", "/home/someone/.var/app/x/.local/state")
    monkeypatch.setenv("HOST_XDG_STATE_HOME", str(tmp_path / "host-state"))
    assert linuxproxy._state_home() == tmp_path / "host-state"
    monkeypatch.delenv("HOST_XDG_STATE_HOME")
    assert str(linuxproxy._state_home()).endswith("/.local/state")
    assert ".var/app" not in str(linuxproxy._state_home())


def test_diagnostics_name_the_package(flatpak):
    assert diagnostics._package() == "Flatpak"
    assert "(Flatpak)" in diagnostics.report(
        default_settings(), False, False, 0, {}, "GTK 4")


def test_metainfo_lists_this_version_first():
    tree = ElementTree.parse(os.path.join(
        _ROOT, "packaging", "io.github.SpiderX09.HelloShard.metainfo.xml"))
    releases = [r.get("version") for r in tree.getroot().iter("release")]
    assert releases[0] == helloshard.__version__
    assert tree.getroot().findtext("id") == helloshard.APP_ID


def test_manifest_and_desktop_entry_agree_with_the_app():
    with open(os.path.join(_ROOT, "packaging", "flatpak",
                           f"{helloshard.APP_ID}.yml"), encoding="utf-8") as manifest:
        text = manifest.read()
    assert re.search(rf"^id: {re.escape(helloshard.APP_ID)}$", text, re.MULTILINE)
    assert "--filesystem=xdg-state/sniper:create" in text     # linuxproxy's folder
    assert linuxproxy._STATE_DIR.name == "sniper"
    with open(os.path.join(_ROOT, "packaging", f"{helloshard.APP_ID}.desktop"),
              encoding="utf-8") as entry:
        assert "Exec=helloshard\n" in entry.read()


def test_readme_names_this_versions_flatpak():
    with open(os.path.join(_ROOT, "README.md"), encoding="utf-8") as readme:
        assert f"helloshard-linux_{helloshard.__version__}_x86_64.flatpak" in readme.read()
