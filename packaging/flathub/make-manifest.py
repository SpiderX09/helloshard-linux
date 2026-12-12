#!/usr/bin/env python3
"""Write the Flatpak manifest in the form Flathub would build it from.

HelloShard is not on Flathub. CI writes this only to run Flathub's linter
on it, as a quality check. It is packaging/flatpak/io.github.SpiderX09.HelloShard.yml
with two changes: HelloShard's source is a release tag of the GitHub
repository instead of this folder, and the app would leave updates to Flathub.

    python3 packaging/flathub/make-manifest.py v2.8.1 COMMIT > io.github.SpiderX09.HelloShard.yml
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "packaging/flatpak/io.github.SpiderX09.HelloShard.yml"
REPOSITORY = "https://github.com/SpiderX09/HelloShard.git"

_DIR_SOURCE = re.compile(r"      - type: dir\n        path: \.\./\.\.\n        skip:\n(?:          - .*\n)+")


def make(tag, commit, text=None):
    if not re.fullmatch(r"v\d+\.\d+\.\d+", tag):
        raise ValueError(f"not a release tag: {tag}")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError(f"not a full commit id: {commit}")
    text = SOURCE.read_text(encoding="utf-8") if text is None else text
    # Drop the comment on building from this checkout.
    text = re.sub(r"\A(#.*\n)+", "", text)
    if text.count("  - --filesystem=~/.local/state/sniper:create\n") != 1:
        raise ValueError("finish-args changed: update make-manifest.py")
    text = text.replace(
        "  - --filesystem=~/.local/state/sniper:create\n",
        "  - --filesystem=~/.local/state/sniper:create\n"
        "  # Updates come from Flathub: no checks with GitHub.\n"
        "  - --env=HELLOSHARD_UPDATES=flathub\n")
    git_source = (
        "      - type: git\n"
        f"        url: {REPOSITORY}\n"
        f"        tag: {tag}\n"
        f"        commit: {commit}\n"
        "        x-checker-data:\n"
        "          type: git\n"
        "          tag-pattern: ^v([\\d.]+)$\n")
    text, count = _DIR_SOURCE.subn(lambda _match: git_source, text)
    if count != 1:
        raise ValueError("HelloShard's source changed: update make-manifest.py")
    return text


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sys.stdout.write(make(sys.argv[1], sys.argv[2]))
