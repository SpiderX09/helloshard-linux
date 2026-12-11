"""Splitting methods and Find What Works, against simulated filters."""
from __future__ import annotations

import shutil
import socket
import ssl
import struct
import subprocess
import threading

import pytest

from helloshard import finder, proxy, shaping

SITE = "blocked.test"


def _client_hello(site=SITE):
    tls = ssl.create_default_context().wrap_bio(ssl.MemoryBIO(), out := ssl.MemoryBIO(),
                                                server_hostname=site)
    with pytest.raises(ssl.SSLWantReadError):
        tls.do_handshake()
    data = out.read()
    return data[:5 + int.from_bytes(data[3:5], "big")]


def _records(stream):
    """Split a byte stream into TLS records."""
    out = []
    while stream:
        size = 5 + int.from_bytes(stream[3:5], "big")
        out.append(stream[:size])
        stream = stream[size:]
    return out


# ── Methods ──────────────────────────────────────────────────────────────────

def test_site_name_is_found():
    hello = _client_hello("a-rather-long-name.example.org")
    start, end = shaping.find_sni(hello)
    assert hello[start:end] == b"a-rather-long-name.example.org"
    for broken in (b"", b"\x17\x03\x01\x00\x05hello", hello[:60], b"\x16" * 80):
        assert shaping.find_sni(broken) is None


@pytest.mark.parametrize("method", range(len(shaping.METHODS)))
def test_every_method_keeps_the_handshake_intact(method):
    hello = _client_hello()
    pieces = shaping.plan(hello, method, 2)
    assert len(pieces) > 1
    joined = b"".join(pieces)
    if method in (shaping.PIECES, shaping.SPLIT_NAME):
        assert joined == hello
        return
    records = _records(joined)
    assert len(records) == 2
    assert all(r[:3] == hello[:3] for r in records)
    assert b"".join(r[5:] for r in records) == hello[5:]
    assert not any(SITE.encode() in r for r in records)


def test_split_name_cuts_through_the_name():
    pieces = shaping.plan(_client_hello(), shaping.SPLIT_NAME, 2)
    assert len(pieces) == 3
    assert not any(SITE.encode() in p for p in pieces)


def test_without_a_name_every_method_falls_back_to_pieces():
    record = b"\x16\x03\x01\x00\x06" + b"\x01" + b"\x00" * 5
    for method in range(len(shaping.METHODS)):
        assert shaping.plan(record, method, 3) == shaping._pieces(record, 3)


# ── A real TLS site behind simulated filters ─────────────────────────────────

@pytest.fixture(scope="module")
def certificate(tmp_path_factory):
    if not shutil.which("openssl"):
        pytest.skip("needs openssl")
    folder = tmp_path_factory.mktemp("cert")
    for name in (SITE, "elsewhere.test"):
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
             "-subj", f"/CN={name}", "-addext", f"subjectAltName=DNS:{name}",
             "-keyout", str(folder / f"{name}.key"), "-out", str(folder / f"{name}.pem")],
            check=True, capture_output=True)
    return folder


def _site(certificate, name=SITE, port=0):
    """A tiny HTTPS site. Returns its port."""
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    context.load_cert_chain(certificate / f"{name}.pem", certificate / f"{name}.key")
    listener = socket.create_server(("127.0.0.1", port))

    def serve(raw):
        try:
            with context.wrap_socket(raw, server_side=True) as conn:
                conn.recv(4096)
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")
        except OSError:
            pass

    def loop():
        while True:
            raw, _ = listener.accept()
            threading.Thread(target=serve, args=(raw,), daemon=True).start()

    threading.Thread(target=loop, daemon=True).start()
    return listener.getsockname()[1]


def _filter(upstream, joins_records, address="127.0.0.1", port=0):
    """A filter in front of `upstream` that resets any connection whose
    ClientHello shows the blocked name: in a single TLS record, or, when
    `joins_records`, anywhere in the handshake. Returns its port."""
    listener = socket.create_server((address, port))

    def reset(sock):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        sock.close()

    def pump(src, dst):
        try:
            while data := src.recv(65536):
                dst.sendall(data)
        except OSError:
            pass
        finally:
            for sock in (src, dst):
                try: sock.shutdown(socket.SHUT_RDWR)
                except OSError: pass

    def inspect(client):
        stream, handshake = b"", b""
        while len(handshake) < 4 or len(handshake) < 4 + int.from_bytes(handshake[1:4], "big"):
            data = client.recv(65536)
            if not data:
                return client.close()
            stream += data
            records = []
            while len(stream) >= 5 and len(stream) >= 5 + int.from_bytes(stream[3:5], "big"):
                size = 5 + int.from_bytes(stream[3:5], "big")
                records.append(stream[:size])
                stream = stream[size:]
            for record in records:
                handshake += record[5:]
                if SITE.encode() in (handshake if joins_records else record):
                    return reset(client)
            # hold back what has been read, to forward once it is approved
            client_bytes.setdefault(client, b"")
            client_bytes[client] += b"".join(records)
        server = socket.create_connection(("127.0.0.1", upstream))
        server.sendall(client_bytes.pop(client) + stream)
        threading.Thread(target=pump, args=(server, client), daemon=True).start()
        pump(client, server)

    client_bytes = {}

    def loop():
        while True:
            client, _ = listener.accept()
            threading.Thread(target=inspect, args=(client,), daemon=True).start()

    threading.Thread(target=loop, daemon=True).start()
    return listener.getsockname()[1]


def _search(certificate, port):
    context = finder._context()
    context.load_verify_locations(certificate / f"{SITE}.pem")
    return finder.find(SITE, port=port, context=context,
                       resolve=lambda *a, **k: "127.0.0.1",
                       ordinary=lambda site: "127.0.0.1")


def test_a_record_filter_is_beaten_by_splitting_records(certificate):
    results = _search(certificate, _filter(_site(certificate), joins_records=False))
    by_method = {(a.method, a.frag): a for a in results}
    assert not by_method[(finder.DIRECT, 0)].ok
    assert by_method[(finder.DIRECT, 0)].problem == finder.RESET
    assert by_method[(shaping.RECORDS, 2)].ok
    assert by_method[(shaping.RECORDS_PIECES, 2)].ok
    assert not by_method[(shaping.PIECES, 2)].ok
    kind, best = finder.verdict(results)
    assert kind == "found" and best.method == shaping.RECORDS


def test_a_filter_that_joins_records_is_reported_honestly(certificate):
    results = _search(certificate, _filter(_site(certificate), joins_records=True))
    assert not any(a.ok for a in results)
    assert finder.verdict(results) == ("no-luck", None)


def test_an_open_site_needs_no_help(certificate):
    assert finder.verdict(_search(certificate, _site(certificate)))[0] == "not-blocked"


def test_a_site_answered_by_someone_else_is_intercepted(certificate):
    results = _search(certificate, _site(certificate, "elsewhere.test"))
    assert {a.problem for a in results} == {finder.INTERCEPTED}
    assert finder.verdict(results) == ("intercepted", None)


def test_an_unreachable_site_is_probably_blocked_by_address():
    closed = socket.create_server(("127.0.0.1", 0))
    port = closed.getsockname()[1]
    closed.close()
    results = finder.find(SITE, port=port, resolve=lambda *a, **k: "127.0.0.1",
                          ordinary=lambda site: "127.0.0.1")
    assert finder.verdict(results) == ("ip-blocked", None)


def test_a_site_blocked_only_at_the_networks_address_needs_no_splitting(certificate):
    """The network's DNS gives an address behind a filter; secure DNS gives
    another, unfiltered one. Without HelloShard it is blocked, yet no
    splitting is needed: secure DNS alone gets through."""
    port = _site(certificate)
    _filter(port, joins_records=True, address="127.0.0.2", port=port)
    context = finder._context()
    context.load_verify_locations(certificate / f"{SITE}.pem")
    results = finder.find(SITE, port=port, context=context,
                          resolve=lambda *a, **k: "127.0.0.1",
                          ordinary=lambda site: "127.0.0.2")
    assert results[0].method == finder.ORDINARY and not results[0].ok
    assert finder.verdict(results)[0] == "dns"


def test_a_site_the_networks_dns_will_not_find_needs_no_splitting(certificate):
    def no_answer(site):
        raise socket.gaierror("not found")
    context = finder._context()
    context.load_verify_locations(certificate / f"{SITE}.pem")
    results = finder.find(SITE, port=_site(certificate), context=context,
                          resolve=lambda *a, **k: "127.0.0.1", ordinary=no_answer)
    assert results[0].problem == finder.DNS
    assert finder.verdict(results)[0] == "dns"


def test_without_secure_dns_the_route_without_helloshard_is_not_tried_twice():
    assert finder.candidates(False) == finder.CANDIDATES
    assert finder.candidates(True)[0] == (finder.ORDINARY, 0)
    assert finder.label(finder.DIRECT, 0) == "Secure DNS only"
    assert finder.label(finder.DIRECT, 0, use_doh=False) == "Without HelloShard"
    assert finder.label(finder.ORDINARY, 0) == "Without HelloShard"


def test_the_proxy_uses_the_chosen_method(certificate):
    """Through HelloShard itself, set to split records, past the record filter."""
    gate = _filter(_site(certificate), joins_records=False)
    for method, should_pass in ((shaping.PIECES, False), (shaping.RECORDS, True)):
        listener = socket.create_server(("127.0.0.1", 0))

        def serve(m=method):
            client, _ = listener.accept()
            proxy.handle_client(client, False, 2, __import__("queue").Queue(), shape=m)

        threading.Thread(target=serve, daemon=True).start()
        raw = socket.create_connection(listener.getsockname())
        raw.sendall(b"CONNECT 127.0.0.1:%d HTTP/1.1\r\n\r\n" % gate)
        reply = b""
        while not reply.endswith(b"\r\n\r\n"):
            reply += raw.recv(1)
        context = ssl.create_default_context(cafile=str(certificate / f"{SITE}.pem"))
        raw.settimeout(5)
        try:
            with context.wrap_socket(raw, server_hostname=SITE) as tls:
                tls.sendall(b"GET / HTTP/1.1\r\n\r\n")
                passed = tls.recv(20).startswith(b"HTTP/1.1 200")
        except (OSError, ssl.SSLError):
            passed = False
        assert passed is should_pass, shaping.METHODS[method][0]


def test_sites_are_cleaned_up():
    assert finder.clean_site(" https://Example.ORG/page?q=1 ") == "example.org"
    assert finder.clean_site("user@example.org:443") == "example.org"
    for bad in ("", "nas", "1.2.3.4", "exa mple.org", "example.org:8443", "-a.org"):
        assert finder.clean_site(bad) is None


def test_piece_size_matters_only_where_it_is_used():
    assert shaping.key(shaping.RECORDS, 2) == shaping.key(shaping.RECORDS, 7)
    assert shaping.key(shaping.PIECES, 2) != shaping.key(shaping.PIECES, 1)
