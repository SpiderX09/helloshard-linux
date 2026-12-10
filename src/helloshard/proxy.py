"""Per-connection handling: connect to the remote, fragment the ClientHello,
relay bytes, and parse the HTTP/CONNECT request line.

Requests addressed to HelloShard itself are answered here and never proxied. A
proxy request aimed back at HelloShard's own port is refused with 508 instead of
connecting HelloShard to itself.
"""
from __future__ import annotations

import socket
import threading
import time

from helloshard.config import BUFFER, CONNECT_TIMEOUT, REQUEST_HEADER_TIMEOUT, _HOP_BY_HOP
from helloshard.dns import resolve_doh

# Target names that reach HelloShard's own listening socket on 127.0.0.1.
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "[::1]"})

_NOT_FOUND = (b"HTTP/1.1 404 Not Found\r\n"
              b"Content-Length: 0\r\nConnection: close\r\n\r\n")
_LOOP_DETECTED = (b"HTTP/1.1 508 Loop Detected\r\n"
                  b"Content-Length: 0\r\nConnection: close\r\n\r\n")


def _enable_keepalive(sock):
    """Turn on TCP keepalive on a remote socket.

    After connect() the socket is switched to blocking (settimeout(None)) and
    the relay loop sits in recv(). If the peer vanishes without a FIN/RST
    (laptop sleep, Wi-Fi change, NAT idle-timeout) that recv() blocks forever
    and leaks the handler plus its two relay threads. Keepalive lets the OS
    detect the dead peer so recv() raises and the threads unwind.
    """
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    except OSError:
        return


def connect_remote(host, port, use_doh, log_q, doh_url=None):
    ip = resolve_doh(host, use_doh, log_q, custom_doh_url=doh_url)
    family = socket.AF_INET6 if ":" in ip else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        sock.settimeout(CONNECT_TIMEOUT)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.connect((ip, port))
        _enable_keepalive(sock)
        sock.settimeout(None)
    except Exception:
        try: sock.close()
        except OSError: pass
        raise
    return sock


def send_fragmented(sock, data, frag):
    if frag < 1:
        frag = 1
    off = 0
    n = len(data)
    while off < n:
        end = min(off + frag, n)
        chunk_off = off
        while chunk_off < end:
            sent = sock.send(data[chunk_off:end])
            if sent == 0:
                raise OSError("socket closed during fragmented send")
            chunk_off += sent
        off = end


def is_client_hello(d):
    return len(d) > 5 and d[0] == 0x16 and d[1] == 0x03 and d[5] == 0x01


def relay(a, b):
    def pump(s, d):
        try:
            while True:
                c = s.recv(BUFFER)
                if not c: break
                d.sendall(c)
        except OSError:
            pass
        finally:
            try: d.shutdown(socket.SHUT_WR)
            except OSError: pass

    t1 = threading.Thread(target=pump, args=(a, b), daemon=True)
    t2 = threading.Thread(target=pump, args=(b, a), daemon=True)
    t1.start(); t2.start(); t1.join(); t2.join()


def handle_connect(client, host, port, use_doh, frag, log_q, doh_url=None):
    remote = None
    try:
        try:
            remote = connect_remote(host, port, use_doh, log_q, doh_url=doh_url)
        except Exception as e:
            log_q.put(("ERROR", f"Could not connect to {host}:{port} -> {e}"))
            try: client.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
            except OSError: pass
            return
        try:
            client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
        except OSError:
            return
        try:
            first = client.recv(BUFFER)
        except OSError:
            return
        if not first:
            return
        try:
            if is_client_hello(first):
                log_q.put(("INFO", f"[frag {frag}B]  {host}:{port}"))
                send_fragmented(remote, first, frag)
            else:
                remote.sendall(first)
        except OSError as e:
            log_q.put(("DEBUG", f"initial send failed for {host}:{port}: {e}"))
            return
        relay(client, remote)
    finally:
        if remote is not None:
            try: remote.close()
            except OSError: pass


def _strip_hop_by_hop(headers_block):
    header_block, separator, body = headers_block.partition(b"\r\n\r\n")
    if not separator:
        return headers_block

    lines = header_block.split(b"\r\n")
    connection_tokens = set()
    for line in lines:
        name, sep, value = line.partition(b":")
        if sep and name.strip().lower() in (b"connection", b"proxy-connection"):
            connection_tokens.update(
                token.strip().lower() for token in value.split(b",") if token.strip())

    # Transfer-Encoding and Trailer remain because the body is forwarded
    # unchanged. Removing either while passing through chunk framing would
    # make the upstream parse the request body incorrectly.
    removed = _HOP_BY_HOP | connection_tokens
    if b"upgrade" in connection_tokens:
        # A protocol upgrade needs both headers to reach the upstream. relay()
        # already forwards the upgraded byte stream in both directions.
        removed.discard(b"connection")
        removed.discard(b"upgrade")

    out = []
    for line in lines:
        name, sep, _ = line.partition(b":")
        if sep and name.strip().lower() in removed:
            continue
        out.append(line)
    return b"\r\n".join(out) + separator + body


def _split_host_port(authority, default_port):
    """Split a 'host:port' authority into (host, port), or None if malformed.

    A bracketed IPv6 literal ('[2001:db8::1]:443' or '[2001:db8::1]') has its
    brackets stripped so the bare address reaches the resolver, which rejects
    the bracketed form.
    """
    if authority.startswith("["):
        end = authority.find("]")
        if end == -1:
            return None
        host, tail = authority[1:end], authority[end + 1:]
        if not tail:
            return host, default_port
        if not tail.startswith(":"):
            return None
        port_s = tail[1:]
    elif ":" in authority:
        host, _, port_s = authority.rpartition(":")
    else:
        return authority, default_port
    try:
        return host, int(port_s)
    except ValueError:
        return None


def _http_target(url):
    """(host, port, path) of an absolute-form request URL such as
    'http://host:port/path', or None if the URL is malformed."""
    if not url.lower().startswith("http://"):
        return None
    s = url[7:]
    cuts = [i for i in (s.find("/"), s.find("?"), s.find("#")) if i >= 0]
    cut = min(cuts) if cuts else len(s)
    hp = s[:cut]
    suffix = s[cut:]
    if "#" in suffix:
        suffix = suffix.split("#", 1)[0]
    if suffix.startswith("?"):
        path = "/" + suffix
    elif suffix.startswith("#"):
        path = "/"
    else:
        path = suffix or "/"
    parsed = _split_host_port(hp, 80)
    if parsed is None or not parsed[0] or not 1 <= parsed[1] <= 65535:
        return None
    return parsed[0], parsed[1], path


def handle_http(client, method, url, headers, use_doh, log_q, doh_url=None):
    target = _http_target(url)
    if target is None:
        log_q.put(("ERROR", f"Bad port in URL: {url[:80]}"))
        try: client.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        except OSError: pass
        return
    host, port, path = target

    remote = None
    try:
        try:
            remote = connect_remote(host, port, use_doh, log_q, doh_url=doh_url)
        except Exception as e:
            # Surface an unreachable/unresolvable target as a defined 502,
            # exactly as the CONNECT path does — never a silent client drop.
            # An IPv6-only target on an IPv4-only host fails cleanly here,
            # rather than collapsing the machine's connectivity state.
            log_q.put(("ERROR", f"Could not connect to {host}:{port} -> {e}"))
            try: client.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
            except OSError: pass
            return
        try:
            remote.sendall(f"{method} {path} HTTP/1.1\r\n".encode() + _strip_hop_by_hop(headers))
        except OSError as e:
            log_q.put(("DEBUG", f"initial send failed for {host}:{port}: {e}"))
            return
        relay(client, remote)
    finally:
        if remote is not None:
            try: remote.close()
            except OSError: pass


def _is_own_port(host, port, listen_port):
    """True if host:port is HelloShard's own listening socket. Proxying such a
    request would only connect HelloShard to itself, eating a connection slot
    per hop. Other loopback ports are proxied as usual."""
    return (listen_port is not None and port == listen_port
            and host.lower() in _LOOPBACK_HOSTS)


def _refuse_loop(client, log_q):
    log_q.put(("WARNING", "Refused a request to HelloShard's own port (loop)."))
    try: client.sendall(_LOOP_DETECTED)
    except OSError: pass


def handle_client(client, use_doh, frag, log_q, listen_port=None, doh_url=None):
    """Serve one client connection and refuse loops back to our own port."""
    try:
        raw = b""
        header_deadline = time.monotonic() + REQUEST_HEADER_TIMEOUT
        while b"\r\n\r\n" not in raw:
            remaining = header_deadline - time.monotonic()
            if remaining <= 0:
                try:
                    client.sendall(
                        b"HTTP/1.1 408 Request Timeout\r\n"
                        b"Content-Length: 0\r\nConnection: close\r\n\r\n")
                except OSError:
                    pass
                return
            client.settimeout(remaining)
            c = client.recv(BUFFER)
            if not c: return
            raw += c
            if len(raw) > 65536:
                try:
                    client.sendall(
                        b"HTTP/1.1 431 Request Header Fields Too Large\r\n"
                        b"Content-Length: 0\r\nConnection: close\r\n\r\n")
                except OSError:
                    pass
                return
        client.settimeout(None)
        hb, _, body = raw.partition(b"\r\n\r\n")
        lines = hb.split(b"\r\n")
        parts = lines[0].decode(errors="replace").split(" ", 2)
        if len(parts) < 2 or not parts[0] or not parts[1]:
            client.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            return
        method, url = parts[0], parts[1]
        rh = b"\r\n".join(lines[1:]) + b"\r\n\r\n"
        if url.startswith("/"):
            # Origin-form: a request to HelloShard, never one to proxy. (Passed
            # on, it would try to resolve an empty host.)
            try: client.sendall(_NOT_FOUND)
            except OSError: pass
        elif method.upper() == "CONNECT":
            parsed = _split_host_port(url, 443)
            if parsed is None or not parsed[0] or not 1 <= parsed[1] <= 65535:
                client.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                return
            host, port = parsed
            if _is_own_port(host, port, listen_port):
                _refuse_loop(client, log_q)
                return
            log_q.put(("INFO", f"CONNECT  {host}:{port}"))
            handle_connect(client, host, port, use_doh, frag, log_q,
                           doh_url=doh_url)
        else:
            target = _http_target(url)
            if target is None:
                client.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                return
            if target is not None and _is_own_port(target[0], target[1], listen_port):
                _refuse_loop(client, log_q)
                return
            log_q.put(("INFO", f"{method}  {url[:80]}"))
            handle_http(client, method, url, rh + body, use_doh, log_q,
                        doh_url=doh_url)
    except Exception as e:
        log_q.put(("DEBUG", f"handle_client: {e}"))
    finally:
        try: client.close()
        except OSError: pass
