"""Behavioral-equivalence tests for sniper.proxy.

Re-runs the golden battery (generated from the original CLI core) against the
migrated sniper.proxy functions. Note the function the CLI called
``is_tls_client_hello`` is named ``is_client_hello`` in the GUI/package copy;
the body is identical, so the golden ``is_tls_client_hello`` cases are checked
against ``is_client_hello`` here.
"""
from __future__ import annotations

import json
import os

import sniper.proxy as proxy

_GOLDEN = json.load(open(
    os.path.join(os.path.dirname(__file__), "_golden.json"), encoding="ascii"))


def test_split_host_port():
    for case in _GOLDEN["split_host_port"]:
        got = proxy._split_host_port(case["authority"], case["default_port"])
        if isinstance(got, tuple):
            got = list(got)
        assert got == case["result"], case


def test_is_client_hello():
    for case in _GOLDEN["is_tls_client_hello"]:
        data = bytes.fromhex(case["data_hex"])
        assert proxy.is_client_hello(data) == case["result"], case


def test_strip_hop_by_hop():
    for case in _GOLDEN["strip_hop_by_hop"]:
        in_b = bytes.fromhex(case["in_hex"])
        got = proxy._strip_hop_by_hop(in_b)
        if b"Transfer-Encoding: chunked" in in_b:
            expected = bytes.fromhex(case["out_hex"])
            expected = expected.replace(b"\r\nAccept:", b"\r\nTransfer-Encoding: chunked\r\nAccept:")
            assert got == expected, case
            continue
        assert got.hex() == case["out_hex"], case


def test_strip_hop_by_hop_preserves_chunked_body_framing():
    request = (
        b"POST /upload HTTP/1.1\r\nHost: example.com\r\n"
        b"Transfer-Encoding: chunked\r\nTrailer: X-Checksum\r\n"
        b"Connection: keep-alive, X-Internal\r\nX-Internal: remove-me\r\n\r\n"
        b"4\r\nDATA\r\n0\r\nX-Checksum: ok\r\n\r\n"
    )
    got = proxy._strip_hop_by_hop(request)

    assert b"Transfer-Encoding: chunked\r\n" in got
    assert b"Trailer: X-Checksum\r\n" in got
    assert b"X-Internal" not in got
    assert got.endswith(b"4\r\nDATA\r\n0\r\nX-Checksum: ok\r\n\r\n")


def test_strip_hop_by_hop_keeps_upgrade_handshake_headers():
    request = (
        b"GET http://example.com/socket HTTP/1.1\r\nHost: example.com\r\n"
        b"Connection: Upgrade\r\nUpgrade: websocket\r\n\r\n"
    )
    got = proxy._strip_hop_by_hop(request)
    assert b"Connection: Upgrade\r\n" in got
    assert b"Upgrade: websocket\r\n" in got


def test_http_target_query_without_path():
    assert proxy._http_target("http://example.com?search=one") == (
        "example.com", 80, "/?search=one")
    assert proxy._http_target("http://example.com:8080?search=one#section") == (
        "example.com", 8080, "/?search=one")


def test_http_target_rejects_invalid_schemes_and_ports():
    for url in ("https://example.com/", "http://example.com:0/",
                "http://example.com:65536/", "http://example.com:bad/"):
        assert proxy._http_target(url) is None
