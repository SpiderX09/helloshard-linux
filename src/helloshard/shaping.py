"""Ways to send the TLS ClientHello so a filter cannot read the site's name.

The ClientHello names the site in plain text (the SNI). A filter that reads
only the first packet, or a single TLS record, misses a name that is split.
Each method turns one ClientHello record into the pieces to send, each sent as
its own TCP write. The server always receives exactly the same handshake.
"""
from __future__ import annotations

import time

from helloshard.i18n import N_, _, ngettext

PIECES, SPLIT_NAME, RECORDS, RECORDS_PIECES, AUTO = range(5)

# (title, description), indexed by method number. The order is stored in
# settings, so new methods go at the end.
METHODS = (
    (N_("Small pieces"), N_("Sends the start of each connection a few bytes at a time")),
    (N_("Name split"), N_("Cuts the start of each connection through the site's name. "
                          "Fastest")),
    (N_("Record split"), N_("Divides the site's name between two TLS records. Gets past "
                            "filters that join pieces back together")),
    (N_("Record split + pieces"), N_("Both at once. Most thorough, slowest")),
    (N_("Automatic"), N_("Tries each method on a site that is blocked, and remembers "
                         "the one that gets through")),
)

# Methods that use the piece size.
USES_PIECE_SIZE = (PIECES, RECORDS_PIECES)
# Methods that show the piece size setting: Automatic may fall back to pieces.
SHOWS_PIECE_SIZE = USES_PIECE_SIZE + (AUTO,)


def title(method):
    return _(METHODS[method][0])


def explanation(method):
    return _(METHODS[method][1])


def describe(method, frag):
    if method in USES_PIECE_SIZE:
        return ngettext("{method}, {size} byte", "{method}, {size} bytes", frag).format(
            method=title(method), size=frag)
    return title(method)


def key(method, frag):
    """What identifies a setting: the piece size matters only where it is used."""
    return (method, frag if method in USES_PIECE_SIZE else None)


def find_sni(record):
    """(start, end) of the site name inside a ClientHello record, or None.
    Never raises on malformed input."""
    try:
        if record[0] != 0x16 or record[5] != 0x01:
            return None
        off = 5 + 4 + 2 + 32                            # headers, version, random
        off += 1 + record[off]                          # session id
        off += 2 + int.from_bytes(record[off:off + 2], "big")   # cipher suites
        off += 1 + record[off]                          # compression methods
        end = off + 2 + int.from_bytes(record[off:off + 2], "big")
        off += 2
        while off + 4 <= end:
            kind = int.from_bytes(record[off:off + 2], "big")
            size = int.from_bytes(record[off + 2:off + 4], "big")
            if kind == 0:                               # server_name
                # list length (2), name type (1), name length (2), name
                name_len = int.from_bytes(record[off + 7:off + 9], "big")
                start = off + 9
                if record[off + 6] != 0 or start + name_len > len(record) or not name_len:
                    return None
                return start, start + name_len
            off += 4 + size
    except IndexError:
        return None
    return None


def _cut(data, points):
    points = sorted({p for p in points if 0 < p < len(data)})
    return [data[a:b] for a, b in zip([0] + points, points + [len(data)])]


def _pieces(data, frag):
    frag = max(1, frag)
    return [data[i:i + frag] for i in range(0, len(data), frag)]


def _records(record, cut):
    """Split one TLS record's payload at `cut` (an offset into the record)."""
    header, payload = record[:3], record[5:]
    cut -= 5
    parts = [payload[:cut], payload[cut:]]
    return [header + len(p).to_bytes(2, "big") + p for p in parts if p]


def plan(record, method, frag):
    """The writes for one complete ClientHello record."""
    if method == AUTO:
        # Callers try each real method themselves; on its own, the first.
        method = SPLIT_NAME
    sni = find_sni(record)
    if method == PIECES or sni is None:
        return _pieces(record, frag)
    start, end = sni
    middle = (start + end) // 2
    if method == SPLIT_NAME:
        return _cut(record, (start + 1, middle))
    split = _records(record, middle)
    if method == RECORDS:
        return split
    return _pieces(b"".join(split), frag)


def send_hello(sock, record, method, frag, pause=0.0):
    """Send `record` the chosen way. TCP_NODELAY must be on."""
    for index, piece in enumerate(plan(record, method, frag)):
        if index and pause:
            time.sleep(pause)
        sock.sendall(piece)
