"""MAC address helpers, incl. guessing which Deco unit a Wi-Fi radio (BSSID) belongs to."""
from __future__ import annotations


def norm(mac: str | None) -> str | None:
    if not mac:
        return None
    hexdigits = "".join(c for c in mac.lower() if c in "0123456789abcdef")
    if len(hexdigits) != 12:
        return None
    return ":".join(hexdigits[i:i + 2] for i in range(0, 12, 2))


def _as_int(mac: str) -> int:
    return int(mac.replace(":", ""), 16)


def _mask_local_bit(mac: str) -> int:
    # Radios often set the "locally administered" bit (0x02) of the first byte
    # on top of the unit's base MAC, so ignore it when comparing.
    return _as_int(mac) & ~(0x02 << 40)


def bssid_to_node(bssid: str | None, node_macs: list[str], overrides: dict[str, str] | None = None,
                  max_distance: int = 16) -> str | None:
    """Best-guess the Deco unit MAC that broadcasts `bssid`.

    Deco radios use addresses a few steps away from the unit's own MAC, so pick
    the nearest unit MAC within `max_distance`.
    """
    b = norm(bssid)
    if not b:
        return None
    if overrides and b in overrides:
        return norm(overrides[b])
    best, best_d = None, max_distance + 1
    for m in node_macs:
        nm = norm(m)
        if not nm:
            continue
        d = abs(_mask_local_bit(b) - _mask_local_bit(nm))
        if d < best_d:
            best, best_d = nm, d
    return best
