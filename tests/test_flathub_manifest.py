"""The Flathub-form manifest CI lints, made from the one CI builds.

HelloShard is not on Flathub; this only keeps the linter check honest."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_TOOL = Path(__file__).resolve().parents[1] / "packaging/flathub/make-manifest.py"
COMMIT = "0123456789abcdef0123456789abcdef01234567"


def _tool():
    spec = importlib.util.spec_from_file_location("make_manifest", _TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_it_builds_the_tagged_release_and_leaves_updates_to_flathub():
    text = _tool().make("v2.8.1", COMMIT)
    assert "type: dir" not in text and "path: ../.." not in text
    assert "url: https://github.com/SpiderX09/HelloShard.git" in text
    assert f"tag: v2.8.1\n        commit: {COMMIT}\n" in text
    assert "--env=HELLOSHARD_UPDATES=flathub" in text
    assert not text.startswith("#")
    # Everything else is the same as the manifest CI builds and tests.
    source = _tool().SOURCE.read_text()
    for line in source.splitlines():
        if line.startswith("#") or "type: dir" in line or "path: ../.." in line \
                or line.startswith(("        skip:", "          - ")):
            continue
        assert line in text.splitlines(), line


@pytest.mark.parametrize("tag, commit", [("2.8.1", COMMIT), ("v2.8", COMMIT),
                                         ("v2.8.1", "abc123"), ("v2.8.1", COMMIT.upper())])
def test_it_refuses_a_wrong_tag_or_commit(tag, commit):
    with pytest.raises(ValueError):
        _tool().make(tag, commit)
