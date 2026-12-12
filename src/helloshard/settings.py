"""Default values and validation for the Linux desktop settings."""
from __future__ import annotations

# Ports below 1024 need root, which HelloShard never has.
PORT_MIN, PORT_MAX = 1024, 65535
FRAGMENT_MIN, FRAGMENT_MAX = 1, 512

_FIELDS = {
    "port": (8881, PORT_MIN, PORT_MAX),
    "fragment": (2, FRAGMENT_MIN, FRAGMENT_MAX),
    "no_doh": (False, 0, 1),
    "verbose": (False, 0, 1),
    "dns_fallback": (False, 0, 1),     # ordinary DNS when secure DNS fails
    "check_updates": (True, 0, 1),
    "welcomed": (False, 0, 1),
    "skip_local": (True, 0, 1),        # local network devices skip HelloShard
    "method": (4, 0, 4),               # see helloshard.shaping.METHODS; 4 is Automatic
}


def default_settings():
    """Return a fresh mapping containing each setting's default."""
    return {name: field[0] for name, field in _FIELDS.items()}


def sanitize(name, value):
    """Return a valid normalized value, or None when the value is invalid."""
    default, low, high = _FIELDS[name]
    is_switch = isinstance(default, bool)
    if not isinstance(value, int) or (isinstance(value, bool) and not is_switch):
        return None
    if not low <= value <= high:
        return None
    return bool(value) if is_switch else value
