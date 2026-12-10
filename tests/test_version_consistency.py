"""Keep the upstream engine and Linux package versions easy to distinguish."""
from __future__ import annotations

import os
import queue
import re
import struct
import subprocess
import sys

import helloshard
import helloshard.dns as dns

_ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
_SRC = os.path.join(_ROOT, "src")


def _read(*parts):
    with open(os.path.join(_ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def _package_version():
    match = re.search(r"^Version: (\S+)$", _read("packaging", "debian", "control"), re.MULTILINE)
    assert match
    return match.group(1)


def test_upstream_engine_version_remains_semantic():
    assert re.fullmatch(r"\d+\.\d+\.\d+", helloshard.__version__)
    assert helloshard.__version__ == "1.2.1"


def test_linux_package_version_is_current_everywhere():
    version = _package_version()
    assert version == "1.2.1+linux12"
    filename = f"helloshard-linux_{version}_all.deb"
    assert filename in _read("README.md")
    assert filename in _read("README-LINUX.md")
    changelog = _read("CHANGELOG.md")
    releases = re.findall(r"^## (\d+\.\d+\.\d+\+linux\d+)\b", changelog, re.MULTILINE)
    assert releases and releases[0] == version


def test_pixel_icon_is_bundled_as_a_crisp_256px_png():
    with open(os.path.join(_ROOT, "packaging", "helloshard.png"), "rb") as icon:
        data = icon.read(24)
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    assert struct.unpack(">II", data[16:24]) == (256, 256)
    svg = _read("packaging", "helloshard-icon.svg")
    assert 'shape-rendering="crispEdges"' in svg


def test_doh_requests_identify_the_upstream_engine_version(monkeypatch):
    assert dns._DOH_USER_AGENT == "Mozilla/5.0 HelloShard/" + helloshard.__version__
    sent = []

    def fake_get(server_ip, path_with_query, headers, timeout, **kwargs):
        sent.append(headers)
        return 503, b""  # every endpoint fails immediately

    monkeypatch.setattr(dns, "_fragmented_https_get", fake_get)
    monkeypatch.setattr(dns, "_skip_unroutable", lambda ip: False)
    dns._doh_lookup("example.com", "A", 1, queue.Queue())
    assert sent and all(h["User-Agent"] == "Mozilla/5.0 HelloShard/" + helloshard.__version__
                        for h in sent)


def test_no_version_number_is_hardcoded_in_dns():
    assert not re.search(r"HelloShard/\d", _read("src", "helloshard", "dns.py"))


def test_dns_imports_first_without_a_circular_import():
    code = "import helloshard.dns as d, helloshard; assert d._DOH_USER_AGENT.endswith(helloshard.__version__)"
    proc = subprocess.run([sys.executable, "-c", code], env=dict(os.environ, PYTHONPATH=_SRC),
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    assert proc.returncode == 0, proc.stderr
