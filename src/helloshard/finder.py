"""Find What Works: try each way of sending a blocked site's ClientHello.

Each attempt connects straight to the site, the way a browser would, and only
counts as working when the TLS handshake completes with a valid certificate
and the site answers an HTTP request. It sends nothing else anywhere.
"""
from __future__ import annotations

import queue
import re
import socket
import ssl
import threading
import time
from dataclasses import dataclass

from helloshard.dns import resolve_doh
from helloshard.shaping import PIECES, RECORDS, RECORDS_PIECES, SPLIT_NAME, describe, plan

DIRECT = -1          # no splitting at all: tells whether the site is blocked
ATTEMPT_TIMEOUT = 8.0

# What to try, and which working one to recommend first: the lightest.
CANDIDATES = ((DIRECT, 0), (SPLIT_NAME, 2), (RECORDS, 2), (PIECES, 2),
              (RECORDS_PIECES, 2), (PIECES, 1))

# Why an attempt failed, from most to least telling.
DNS, UNREACHABLE, RESET, INTERCEPTED, TIMEOUT, TLS = (
    "dns", "unreachable", "reset", "intercepted", "timeout", "tls")

_HOSTNAME = re.compile(r"(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+"
                       r"[a-z][a-z0-9-]{0,61}[a-z0-9]")


def clean_site(text):
    """'https://Example.org/page' → 'example.org', or None if not a site."""
    site = text.strip().lower()
    site = re.sub(r"^[a-z][a-z0-9+.-]*://", "", site)
    site = re.split(r"[/?#]", site, maxsplit=1)[0].rsplit("@", 1)[-1]
    site = re.sub(r":443$", "", site).rstrip(".")
    return site if _HOSTNAME.fullmatch(site) else None


@dataclass
class Attempt:
    method: int
    frag: int
    ok: bool
    seconds: float
    problem: str = ""

    @property
    def label(self):
        return "No splitting" if self.method == DIRECT else describe(self.method, self.frag)


def _context():
    context = ssl.create_default_context()
    context.set_alpn_protocols(["http/1.1"])
    return context


def attempt(site, method, frag, address, port=443, context=None,
            timeout=ATTEMPT_TIMEOUT):
    """Try one method against an already resolved address."""
    began = time.monotonic()
    deadline = began + timeout

    def result(ok, problem=""):
        return Attempt(method, frag, ok, time.monotonic() - began, problem)

    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        sock.settimeout(timeout)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        try:
            sock.connect((address, port))
        except socket.timeout:
            return result(False, UNREACHABLE)
        except OSError:
            return result(False, UNREACHABLE)

        incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
        tls = (context or _context()).wrap_bio(incoming, outgoing,
                                               server_hostname=site)
        first = [True]

        def flush():
            data = outgoing.read()
            if not data:
                return
            if first[0] and method != DIRECT:
                size = 5 + int.from_bytes(data[3:5], "big")
                for piece in plan(data[:size], method, frag):
                    sock.sendall(piece)
                sock.sendall(data[size:])
            else:
                sock.sendall(data)
            first[0] = False

        def pull():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise socket.timeout()
            sock.settimeout(remaining)
            data = sock.recv(16384)
            if not data:
                raise ConnectionResetError("closed")
            incoming.write(data)

        def call(step):
            while True:
                try:
                    return step()
                except ssl.SSLWantReadError:
                    flush()
                    pull()

        try:
            call(tls.do_handshake)
            flush()
            call(lambda: tls.write(f"HEAD / HTTP/1.1\r\nHost: {site}\r\n"
                                   "Connection: close\r\n\r\n".encode()))
            flush()
            reply = call(lambda: tls.read(5))
        except ssl.SSLCertVerificationError:
            return result(False, INTERCEPTED)
        except socket.timeout:
            return result(False, TIMEOUT)
        except (ConnectionError, ssl.SSLEOFError, ssl.SSLZeroReturnError):
            return result(False, RESET)
        except (ssl.SSLError, OSError):
            return result(False, TLS)
        return result(reply.startswith(b"HTTP/"), "" if reply.startswith(b"HTTP/") else TLS)
    finally:
        sock.close()


def find(site, use_doh=True, doh_url=None, fallback=False, report=None,
         port=443, context=None, resolve=resolve_doh):
    """Try every candidate at once and return the attempts, in CANDIDATES
    order. `report(attempt)` is called from worker threads as each finishes.
    Raises OSError when the site's address cannot be found."""
    address = resolve(site, use_doh, queue.Queue(), custom_doh_url=doh_url or None,
                      allow_fallback=fallback)
    results = [None] * len(CANDIDATES)

    def run(index, method, frag):
        results[index] = attempt(site, method, frag, address, port, context)
        if report is not None:
            report(results[index])

    threads = [threading.Thread(target=run, args=(i, m, f), daemon=True)
               for i, (m, f) in enumerate(CANDIDATES)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results


def verdict(results):
    """(kind, attempt) summing up a finished search:

    ('not-blocked', direct)  the site works without HelloShard's help
    ('found', best)          a method gets through; best is the lightest
    ('ip-blocked', None)     the site cannot be reached at all
    ('intercepted', None)    the network answers in the site's place
    ('no-luck', None)        nothing gets past this filter
    """
    direct, *methods = results
    if direct.ok:
        return "not-blocked", direct
    working = [a for a in methods if a.ok]
    if working:
        return "found", working[0]
    problems = [a.problem for a in results]
    if problems.count(UNREACHABLE) == len(problems):
        return "ip-blocked", None
    if INTERCEPTED in problems:
        return "intercepted", None
    return "no-luck", None
