"""Turn one probe measurement into a 0-100 health score.

Think of it as a report card: every subject (signal, local latency, internet,
DNS, throughput) can only take points away from a perfect 100.
"""
from __future__ import annotations

from typing import Any


def _pen_signal(dbm: float | None) -> tuple[int, str | None]:
    if dbm is None:
        return 0, None
    if dbm >= -60:
        return 0, None
    if dbm >= -67:
        return 5, None
    if dbm >= -72:
        return 15, f"weak signal ({dbm:.0f} dBm)"
    if dbm >= -78:
        return 25, f"poor signal ({dbm:.0f} dBm)"
    return 40, f"very poor signal ({dbm:.0f} dBm)"


def score_report(r: dict[str, Any]) -> tuple[int, list[str]]:
    """Return (score, reasons) for a probe report dict."""
    score = 100
    reasons: list[str] = []

    def take(points: int, why: str | None) -> None:
        nonlocal score
        if points:
            score -= points
            if why:
                reasons.append(why)

    wifi = r.get("wifi") or {}
    if not wifi.get("bssid"):
        return 0, ["probe not connected to Wi-Fi"]
    take(*_pen_signal(wifi.get("signal_dbm")))

    gw = r.get("gateway") or {}
    loss = gw.get("loss_pct")
    if loss is not None and loss > 0:
        take(min(40, round(loss * 4)), f"{loss:.0f}% packet loss to the router")
    if (gw.get("jitter_ms") or 0) > 20:
        take(10, f"unstable local latency (jitter {gw['jitter_ms']:.0f} ms)")
    if (gw.get("avg_ms") or 0) > 30:
        take(10, f"slow local latency ({gw['avg_ms']:.0f} ms)")

    inet = r.get("internet") or {}
    iloss = inet.get("loss_pct")
    if iloss is not None and iloss > (loss or 0):
        extra = iloss - (loss or 0)  # don't double-count loss already seen locally
        if extra > 0:
            take(min(30, round(extra * 3)), f"{iloss:.0f}% packet loss to the internet")
    if (inet.get("avg_ms") or 0) > 80:
        take(10, f"slow internet latency ({inet['avg_ms']:.0f} ms)")

    dns = r.get("dns_ms")
    if dns is not None and dns > 150:
        take(5, f"slow DNS ({dns:.0f} ms)")

    lan = r.get("lan_mbps")
    if lan is not None:
        if lan < 20:
            take(20, f"low local speed ({lan:.0f} Mbps)")
        elif lan < 50:
            take(10, f"mediocre local speed ({lan:.0f} Mbps)")

    return max(0, score), reasons


def grade(score: float | None) -> str:
    if score is None:
        return "unknown"
    if score >= 80:
        return "good"
    if score >= 60:
        return "warning"
    if score >= 40:
        return "serious"
    return "critical"
