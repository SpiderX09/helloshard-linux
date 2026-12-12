"""Translations: files are valid, current, and load for the right language."""
from __future__ import annotations

import importlib.util
import os

import pytest

from helloshard import i18n

_ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def _tool():
    spec = importlib.util.spec_from_file_location(
        "translations", os.path.join(_ROOT, "packaging", "translations.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_translation_files_are_current_and_valid():
    """Template up to date, every language has every text, placeholders kept."""
    assert _tool().problems() == []


def test_german_loads_for_a_german_desktop():
    german = i18n.load({"LANG": "de_DE.UTF-8"})
    assert german.gettext("Settings") == "Einstellungen"
    assert german.ngettext("{method}, {size} byte", "{method}, {size} bytes", 1) \
        == "{method}, {size} Byte"
    assert german.ngettext("{method}, {size} byte", "{method}, {size} bytes", 4) \
        == "{method}, {size} Bytes"
    assert german.gettext("Not in the catalog") == "Not in the catalog"


@pytest.mark.parametrize("environ", [
    {}, {"LANG": "C.UTF-8"}, {"LANG": "en_US.UTF-8"}, {"LANG": "xx_YY.UTF-8"},
    {"LC_ALL": "C", "LANG": "de_DE.UTF-8"},
])
def test_everything_else_stays_english(environ):
    assert i18n.load(environ).gettext("Settings") == "Settings"


def test_language_list_follows_gettext():
    assert i18n.wanted_languages({"LANGUAGE": "fr:de", "LANG": "en_US"}) == ["fr", "de"]
    assert i18n.wanted_languages({"LANG": "de_AT.UTF-8"}) == ["de_AT", "de"]


def test_a_broken_translation_never_stops_the_app(tmp_path, monkeypatch):
    (tmp_path / "de.po").write_text('msgid "Settings"\nmsgstr Einstellungen\n')
    monkeypatch.setattr(i18n, "PO_DIR", tmp_path)
    with pytest.raises(ValueError):
        i18n.load({"LANG": "de_DE"}, folder=tmp_path)
    real_load = i18n.load
    monkeypatch.setattr(i18n, "load", lambda **_k: real_load({"LANG": "de_DE"}, tmp_path))
    assert i18n._install().gettext("Settings") == "Settings"


@pytest.mark.parametrize("language", [c for c in i18n.available() if c != "en"])
def test_every_translated_text_formats_with_the_codes_placeholders(language):
    """A translated text must accept exactly the values the code passes."""
    tool = _tool()
    translation = i18n.load({}, chosen=language)
    for (msgid, plural), _where in tool.extract().items():
        names = {name: "x" for name in tool._placeholders(msgid)}
        for n in (1, 2, 5):
            text = (translation.ngettext(msgid, plural, n) if plural
                    else translation.gettext(msgid))
            text.format(**names)


def test_russian_has_three_plural_forms():
    russian = i18n.load({"LANG": "ru_RU.UTF-8"})
    assert russian.gettext("Settings") == "Настройки"
    forms = {n: russian.ngettext("{method}, {size} byte", "{method}, {size} bytes", n)
             for n in (1, 2, 5, 11, 21, 22)}
    assert forms[1] == forms[21] == "{method}, {size} байт"
    assert forms[2] == forms[22] == "{method}, {size} байта"
    assert forms[5] == forms[11] == "{method}, {size} байт"


def test_the_chosen_language_wins_over_the_systems():
    assert i18n.load({"LANG": "de_DE.UTF-8"}, chosen="ru").gettext("Settings") == "Настройки"
    assert i18n.load({"LANG": "de_DE.UTF-8"}, chosen="en").gettext("Settings") == "Settings"
    assert i18n.load({"LANG": "ru_RU.UTF-8"}, chosen="").gettext("Settings") == "Настройки"
    assert set(i18n.available()) >= {"en", "de", "ru"} and i18n.available()[0] == "en"
    assert all(code in i18n.NAMES for code in i18n.available())


def test_the_choice_is_saved_and_unknown_ones_are_ignored(tmp_path, monkeypatch):
    from helloshard import linuxprefs
    monkeypatch.setattr(linuxprefs, "_PREF_DIR", tmp_path)
    monkeypatch.setattr(linuxprefs, "_LANGUAGE_FILE", tmp_path / "language.json")
    assert i18n.chosen_language() == ""
    linuxprefs.save_language("ru")
    assert i18n.chosen_language() == "ru"
    linuxprefs.save_language("xx")
    assert linuxprefs.load_language() == "xx" and i18n.chosen_language() == ""
    (tmp_path / "language.json").write_text('{"language": "../../etc"}')
    assert linuxprefs.load_language() == ""
    linuxprefs.save_language("")
    assert not (tmp_path / "language.json").exists()


def test_apps_started_from_here_get_the_systems_language_back(monkeypatch):
    monkeypatch.setattr(i18n, "chosen_language", lambda: "ru")
    for before in (None, "de:en"):
        monkeypatch.delenv("HELLOSHARD_LANGUAGE_WAS", raising=False)
        if before is None:
            monkeypatch.delenv("LANGUAGE", raising=False)
        else:
            monkeypatch.setenv("LANGUAGE", before)
        i18n.apply_to_toolkit()          # the real environment, as in the app
        assert os.environ["LANGUAGE"] == "ru"
        given = i18n.environment_for_others(os.environ)
        assert given.get("LANGUAGE") == before and "HELLOSHARD_LANGUAGE_WAS" not in given
    assert i18n.environment_for_others({"PATH": "/bin"}) == {"PATH": "/bin"}


def test_lost_placeholders_are_caught(tmp_path, monkeypatch):
    tool = _tool()
    broken = (i18n.PO_DIR / "de.po").read_text(encoding="utf-8").replace(
        'msgstr "Port {port} wird bereits', 'msgstr "Port {porte} wird bereits')
    (tmp_path / "de.po").write_text(broken, encoding="utf-8")
    (tmp_path / "helloshard.pot").write_text(
        (i18n.PO_DIR / "helloshard.pot").read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(tool, "PO_DIR", tmp_path)
    monkeypatch.setattr(tool, "TEMPLATE", tmp_path / "helloshard.pot")
    assert any("placeholders differ" in p for p in tool.problems())
