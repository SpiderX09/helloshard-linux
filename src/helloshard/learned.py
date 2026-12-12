"""The Automatic method: which way of sending the ClientHello works, per site.

When a site's connection is reset or gets no answer, the proxy tries the next
method on a fresh connection, and remembers the one that got through. Only
sites that need something other than the first method are kept, in a file
that never leaves this computer and is left out of bug reports.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from collections import OrderedDict

from helloshard.shaping import PIECES, RECORDS, RECORDS_PIECES, SPLIT_NAME, USES_PIECE_SIZE

# What to try, lightest first, as Find What Works recommends.
ORDER = (SPLIT_NAME, RECORDS, PIECES, RECORDS_PIECES)
MAX_SITES = 1000
_VERSION = 1


def _default_path():
    from helloshard.linuxproxy import _STATE_DIR
    return _STATE_DIR / "learned-methods.json"


class Learned:
    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self._sites = OrderedDict()
        self._listeners = []
        self._load()

    def _load(self):
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
            sites = stored["sites"] if stored.get("version") == _VERSION else {}
        except (OSError, ValueError, AttributeError, KeyError, TypeError):
            return
        if not isinstance(sites, dict):
            return
        for host, entry in sites.items():
            if (isinstance(host, str) and isinstance(entry, list) and len(entry) == 2
                    and entry[0] in ORDER and isinstance(entry[1], int)
                    and 0 <= entry[1] <= 512):
                self._sites[host] = (entry[0], entry[1])

    def _save(self):
        data = json.dumps({"version": _VERSION,
                           "sites": {h: list(e) for h, e in self._sites.items()}},
                          indent=1)
        temp = None
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd, temp = tempfile.mkstemp(prefix=".learned-", dir=self.path.parent)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(data)
            os.replace(temp, self.path)
            temp = None
        except OSError:
            pass
        finally:
            if temp is not None:
                try: os.unlink(temp)
                except OSError: pass

    def __len__(self):
        with self._lock:
            return len(self._sites)

    def get(self, host):
        with self._lock:
            return self._sites.get(host.lower())

    def order(self, host, frag):
        """(method, piece size) pairs to try for `host`, best guess first."""
        tries = [(m, frag) for m in ORDER]
        known = self.get(host)
        if known is not None:
            method, size = known
            known = (method, size if method in USES_PIECE_SIZE else frag)
            if known in tries:
                tries.remove(known)
            tries.insert(0, known)
        return tries

    def worked(self, host, method, frag):
        """Record what got through. True when that changed what is kept."""
        host = host.lower()
        entry = (method, frag if method in USES_PIECE_SIZE else 0)
        with self._lock:
            if entry[0] == ORDER[0]:
                # The first method needs no record.
                if self._sites.pop(host, None) is None:
                    return False
            elif self._sites.get(host) == entry:
                self._sites.move_to_end(host)
                return False
            else:
                self._sites[host] = entry
                self._sites.move_to_end(host)
                while len(self._sites) > MAX_SITES:
                    self._sites.popitem(last=False)
            self._save()
        self._changed()
        return True

    def forget_all(self):
        with self._lock:
            self._sites.clear()
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                self._save()
        self._changed()

    def listen(self, callback):
        self._listeners.append(callback)

    def _changed(self):
        for callback in list(self._listeners):
            callback()


_shared = None
_shared_lock = threading.Lock()


def shared():
    """The one memory the proxy, Find What Works and Settings use."""
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = Learned(_default_path())
        return _shared
