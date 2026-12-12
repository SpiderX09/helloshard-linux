"""Sites that skip HelloShard: the list, GNOME's exceptions, and the proxy."""
from __future__ import annotations

import json
import queue
import socket
import threading

import pytest

from helloshard import linuxproxy, proxy, skiplist
from test_regressions import _fake_gsettings

ROOT = "org.gnome.system.proxy"
IGNORE = f"{ROOT}|ignore-hosts"


@pytest.mark.parametrize("typed, entry", [
    ("mybank.com", "mybank.com"),
    (" https://Online.MyBank.com/login?x=1 ", "online.mybank.com"),
    ("*.mybank.com", "mybank.com"),
    ("mybank.com:443", "mybank.com"),
    ("nas", "nas"),
    ("192.168.1.20", "192.168.1.20"),
    ("192.168.1.0/24", "192.168.1.0/24"),
    ("192.168.1.7/24", "192.168.1.0/24"),
    ("[2001:db8::1]:443", "2001:db8::1"),
    ("2001:db8::/32", "2001:db8::/32"),
])
def test_entries_are_cleaned_up(typed, entry):
    assert skiplist.clean(typed) == entry


@pytest.mark.parametrize("typed", ["", "   ", "my bank.com", "-a.com", "a.com:x", "*.", "a..b"])
def test_nonsense_is_refused(typed):
    assert skiplist.clean(typed) is None


def test_matching_covers_subdomains_and_networks():
    entries = skiplist.everything(["mybank.com", "10.1.0.0/16", "printer"], local=False)
    for host in ("mybank.com", "online.mybank.com", "MyBank.com.", "10.1.2.3", "printer",
                 "localhost", "127.0.0.1", "[::1]"):
        assert skiplist.matches(host, entries), host
    for host in ("notmybank.com", "mybank.com.evil.org", "10.2.0.1", "192.168.1.1", "printer.org"):
        assert not skiplist.matches(host, entries), host
    assert skiplist.matches("nas.local", skiplist.everything([], local=True))
    assert skiplist.matches("192.168.1.1", skiplist.everything([], local=True))


def test_the_forms_other_programs_read():
    entries = skiplist.everything(["mybank.com", "10.0.0.0/8"], local=False)
    assert entries == ["localhost", "127.0.0.0/8", "::1", "mybank.com", "*.mybank.com",
                       "10.0.0.0/8"]
    assert skiplist.no_proxy(entries) == \
        "localhost,127.0.0.0/8,::1,mybank.com,10.0.0.0/8,127.0.0.1"
    assert skiplist.chromium_bypass(entries).endswith(";10.0.0.0/8;<local>")


def test_the_list_is_saved_privately_and_read_back_carefully(tmp_path):
    path = tmp_path / "skip.json"
    skiplist.save(["mybank.com", "nas"], path)
    assert path.stat().st_mode & 0o777 == 0o600
    assert skiplist.load(path) == ["mybank.com", "nas"]
    path.write_text(json.dumps({"sites": ["MyBank.com", "mybank.com", "bad site", 3]}))
    assert skiplist.load(path) == ["mybank.com"]
    for text in ("nonsense", "[]", '{"sites": "x"}'):
        path.write_text(text)
        assert skiplist.load(path) == []
    assert skiplist.load(tmp_path / "missing.json") == []


# ── GNOME's exceptions ───────────────────────────────────────────────────────

def test_gnome_keeps_its_own_exceptions_and_gets_them_back(tmp_path, monkeypatch):
    own = "['localhost', 'intranet.example']"
    values, _order = _fake_gsettings(tmp_path, monkeypatch, **{IGNORE: own})
    linuxproxy.proxy_enable("127.0.0.1:8881", skiplist.everything(["mybank.com"], False))
    applied = linuxproxy._parse_list(values[IGNORE])
    assert applied[:2] == ["localhost", "intranet.example"]
    assert "*.mybank.com" in applied and applied.count("localhost") == 1
    assert linuxproxy.proxy_update_skip(skiplist.everything(["other.org"], False))
    assert "other.org" in values[IGNORE] and "mybank" not in values[IGNORE]
    linuxproxy.proxy_restore()
    assert values[IGNORE] == own


def test_exceptions_someone_else_changed_are_left_alone(tmp_path, monkeypatch):
    values, _order = _fake_gsettings(tmp_path, monkeypatch, **{IGNORE: "['localhost']"})
    linuxproxy.proxy_enable("127.0.0.1:8881", ["localhost", "mybank.com"])
    values[IGNORE] = "['set.by.someone.else']"
    assert linuxproxy.proxy_update_skip(["localhost", "other.org"]) is False
    linuxproxy.proxy_restore()
    assert values[IGNORE] == "['set.by.someone.else']"


def test_a_recovery_file_from_before_2_7_still_restores(tmp_path, monkeypatch):
    values, _order = _fake_gsettings(tmp_path, monkeypatch, **{
        f"{ROOT}|mode": "'none'", IGNORE: "['localhost']"})
    linuxproxy.proxy_enable("127.0.0.1:8881")
    data = json.loads((tmp_path / "proxy-restore.json").read_text())
    for side in ("original", "applied"):
        del data[side][IGNORE]
    (tmp_path / "proxy-restore.json").write_text(json.dumps(data))
    assert linuxproxy.proxy_update_skip(["localhost", "x.org"]) is False
    assert linuxproxy.proxy_restore() == "restored"
    assert values[f"{ROOT}|mode"] == "'none'"


def test_gsettings_lists_are_read_in_every_form():
    assert linuxproxy._parse_list("@as []") == []
    assert linuxproxy._parse_list("['a', 'b']") == ["a", "b"]
    assert linuxproxy._parse_list("garbage") == []
    assert linuxproxy._format_list(["a", "*.b"]) == "['a', '*.b']"


# ── The proxy itself ─────────────────────────────────────────────────────────

def test_a_listed_site_that_still_comes_through_is_passed_on_unsplit():
    received = []
    server = socket.create_server(("127.0.0.1", 0))

    def serve():
        conn, _ = server.accept()
        data = b""
        while len(data) < 60:
            chunk = conn.recv(4096)
            if not chunk:
                break
            received.append(len(chunk))
            data += chunk
        conn.close()

    threading.Thread(target=serve, daemon=True).start()
    listener = socket.create_server(("127.0.0.1", 0))
    log = queue.Queue()

    def handle():
        client, _ = listener.accept()
        proxy.handle_client(client, False, 1, log, skip=lambda host: host == "127.0.0.1")

    threading.Thread(target=handle, daemon=True).start()
    raw = socket.create_connection(listener.getsockname())
    raw.sendall(b"CONNECT 127.0.0.1:%d HTTP/1.1\r\n\r\n" % server.getsockname()[1])
    reply = b""
    while not reply.endswith(b"\r\n\r\n"):
        reply += raw.recv(1)
    hello = b"\x16\x03\x01\x00\x37\x01" + b"\x00" * 54
    raw.sendall(hello)
    raw.settimeout(5)
    raw.recv(10)
    raw.close()
    assert received[0] == len(hello)
    assert ("INFO", "127.0.0.1: skips HelloShard, passed on unchanged") in list(log.queue)
