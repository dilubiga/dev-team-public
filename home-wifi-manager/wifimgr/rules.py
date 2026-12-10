"""The diagnosis engine: recent measurements in, findings (and proposed fixes) out.

Pure functions only, so every rule can be unit-tested without a network.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from statistics import median
from typing import Any

from .config import Config

SEVERITY_ORDER = {"critical": 0, "serious": 1, "warning": 2, "info": 3}

RECENT_S = 15 * 60
HOUR_S = 60 * 60


@dataclass
class ProposedAction:
    kind: str            # "reboot_node" | "reboot_mesh"
    target: str          # node MAC or "mesh"
    min_level: int       # 1 = allowed under "safe", 2 = only under "autopilot"
    urgent: bool = False  # urgent = run now instead of waiting for quiet hours
    reason: str = ""
    repeat_after_h: float = 0  # don't retry this same fix for the same problem sooner than this


@dataclass
class Finding:
    code: str
    severity: str
    target: str
    title: str
    detail: str
    recommendation: str
    action: ProposedAction | None = None

    @property
    def key(self) -> str:
        return f"{self.code}:{self.target}"


@dataclass
class State:
    now: float
    reports: list[dict[str, Any]]                 # last ~24h, each has ts/probe_id/room/node_mac/score + raw
    node_history: list[tuple[float, list[dict]]]  # (ts, nodes) for the last ~15 min, oldest first
    known_node_macs: set[str] = field(default_factory=set)
    node_names: dict[str, str] = field(default_factory=dict)
    last_mesh_reboot: float | None = None


def _med(values: list[float | None]) -> float | None:
    vals = [v for v in values if v is not None]
    return median(vals) if vals else None


def _g(r: dict, *path: str) -> Any:
    cur: Any = r
    for p in path:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(p)
    return cur


def _by_probe(reports: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in sorted(reports, key=lambda r: r["ts"]):
        out.setdefault(r["probe_id"], []).append(r)
    return out


def _node_label(state: State, mac: str | None) -> str:
    if not mac:
        return "an unknown Deco"
    return state.node_names.get(mac) or mac


def evaluate(state: State, cfg: Config) -> list[Finding]:
    now = state.now
    recent = [r for r in state.reports if now - r["ts"] <= RECENT_S]
    hour = [r for r in state.reports if now - r["ts"] <= HOUR_S]
    day = state.reports
    findings: list[Finding] = []

    findings += _isp_outage(state, recent)
    findings += _silent_probes(state, day)
    findings += _node_offline(state)
    findings += _weak_backhaul(state)
    findings += _degradation(state, recent)
    findings += _slow_dns(recent)
    findings += _interference(recent, cfg)
    findings += _not_roaming(recent, cfg, state)
    findings += _weak_room(hour)
    findings += _chronic(state, day)

    findings.sort(key=lambda f: (SEVERITY_ORDER[f.severity], f.code, f.target))
    return findings


# --- individual rules -------------------------------------------------------

def _isp_outage(state: State, recent: list[dict]) -> list[Finding]:
    probes = _by_probe(recent)
    if not probes:
        return []
    down = 0
    for reps in probes.values():
        last = reps[-2:]
        if len(last) >= 1 and all(
            (_g(r, "gateway", "loss_pct") or 0) < 20 and (_g(r, "internet", "loss_pct") or 0) >= 50
            for r in last
        ):
            down += 1
    if down * 2 > len(probes):
        return [Finding(
            "isp_outage", "critical", "internet",
            "Internet is down, but your home Wi-Fi is fine",
            f"{down} of {len(probes)} rooms can reach the Helix but not the internet.",
            "This is on Vidéotron's side (or the Helix's connection to it). Restarting the Decos won't help. "
            "If it lasts, restart the Helix, then check Vidéotron's outage map or call their support. "
            "The Outages log below is your evidence.",
        )]
    return []


def _silent_probes(state: State, day: list[dict]) -> list[Finding]:
    out = []
    for pid, reps in _by_probe(day).items():
        last = reps[-1]
        if state.now - last["ts"] > RECENT_S:
            mins = int((state.now - last["ts"]) / 60)
            out.append(Finding(
                "probe_silent", "warning", pid,
                f"No news from the {last.get('room') or pid} sensor for {mins} min",
                "Either the sensor is unplugged, or Wi-Fi in that room is down hard enough that it can't report.",
                "Check that the sensor is powered. If it is, that room probably lost Wi-Fi.",
            ))
    return out


def _node_offline(state: State) -> list[Finding]:
    hist = state.node_history
    if len(hist) < 3 or hist[-1][0] - hist[0][0] < 8 * 60:
        return []
    out = []
    for mac in sorted(state.known_node_macs):
        bad_everywhere = True
        for _, nodes in hist:
            n = next((n for n in nodes if n.get("mac") == mac), None)
            if n is not None and (n.get("status") in (None, "connected")):
                bad_everywhere = False
                break
        if bad_everywhere:
            name = _node_label(state, mac)
            out.append(Finding(
                "node_offline", "critical", mac,
                f"Deco “{name}” has dropped out of the mesh",
                "It has been missing or disconnected for 10+ minutes.",
                "Unplug it for 10 seconds and plug it back in. If it keeps happening, move it closer to "
                "another Deco or connect it with an Ethernet cable.",
                ProposedAction("reboot_mesh", "mesh", min_level=2,
                               reason=f"{name} dropped out of the mesh"),
            ))
    return out


def _weak_backhaul(state: State) -> list[Finding]:
    if not state.node_history:
        return []
    per_node: dict[str, list[float]] = {}
    roles: dict[str, str] = {}
    for _, nodes in state.node_history:
        for n in nodes:
            roles[n["mac"]] = n.get("role") or ""
            if n.get("signal_5g") is not None:
                per_node.setdefault(n["mac"], []).append(n["signal_5g"])
    out = []
    for mac, sig in per_node.items():
        if roles.get(mac) == "master" or not sig:
            continue
        m = median(sig)
        if m < -72:
            name = _node_label(state, mac)
            action = None
            if m <= -75:
                # One nudge a week at most: if the spot is just bad, restarting won't move the wall.
                action = ProposedAction("reboot_node", mac, min_level=1, repeat_after_h=7 * 24,
                                        reason=f"nudge {name} to pick a better uplink")
            out.append(Finding(
                "weak_backhaul", "warning" if m > -78 else "serious", mac,
                f"Deco “{name}” has a weak link to the rest of the mesh",
                f"Its 5 GHz link to the mesh is at {m:.0f} dBm (aim for -65 dBm or better). Everything connected "
                "to it is slowed down.",
                "Move it 1-2 rooms closer to its parent Deco, out of cabinets and away from appliances, or "
                "use Ethernet between them (best fix).",
                action,
            ))
    return out


def _is_link_trouble(reps: list[dict]) -> bool:
    return (
        (_med([_g(r, "gateway", "loss_pct") for r in reps]) or 0) >= 5
        or (_med([_g(r, "gateway", "jitter_ms") for r in reps]) or 0) > 20
        or (_med([_g(r, "gateway", "avg_ms") for r in reps]) or 0) > 30
    )


def _degradation(state: State, recent: list[dict]) -> list[Finding]:
    by_node: dict[str, list[dict]] = {}
    for r in recent:
        if r.get("node_mac"):
            by_node.setdefault(r["node_mac"], []).append(r)

    sick: dict[str, tuple[float, bool]] = {}
    healthy_elsewhere: dict[str, bool] = {}
    for mac, reps in by_node.items():
        med = _med([r["score"] for r in reps])
        if len(reps) >= 2 and med is not None and med < 50 and _is_link_trouble(reps):
            span = reps[-1]["ts"] - reps[0]["ts"] if reps else 0
            sustained_bad = span >= 10 * 60 and all(r["score"] < 40 for r in reps)
            sick[mac] = (med, sustained_bad and med < 30)
    for mac in by_node:
        others = [r for m, reps in by_node.items() if m != mac for r in reps]
        healthy_elsewhere[mac] = not others or (_med([r["score"] for r in others]) or 0) >= 70

    if len(sick) >= 2:
        urgent = all(u for _, u in sick.values())
        names = ", ".join(_node_label(state, m) for m in sick)
        return [Finding(
            "mesh_degraded", "serious", "mesh",
            "Wi-Fi is struggling all over the house",
            f"Several Decos ({names}) show packet loss or lag to the router at the same time.",
            "A restart of the whole mesh usually clears this. If it comes back often, check that the Helix's "
            "own Wi-Fi is OFF and that the main Deco's cable to the Helix is solid.",
            ProposedAction("reboot_mesh", "mesh", min_level=1, urgent=urgent,
                           reason="packet loss / lag on several Decos"),
        )]

    out = []
    for mac, (med, urgent) in sick.items():
        if not healthy_elsewhere.get(mac, True):
            continue
        name = _node_label(state, mac)
        rooms = sorted({r.get("room") or r["probe_id"] for r in by_node[mac]})
        out.append(Finding(
            "node_degraded", "serious", mac,
            f"Deco “{name}” is misbehaving",
            f"Rooms on it ({', '.join(rooms)}) score {med:.0f}/100 with packet loss or lag, while the rest "
            "of the house is fine.",
            "Restarting that Deco usually fixes it. If it keeps happening, it may be overheating or too far "
            "from the others.",
            ProposedAction("reboot_node", mac, min_level=1, urgent=urgent,
                           reason=f"{name}: rooms on it at {med:.0f}/100"),
        ))
    return out


def _slow_dns(recent: list[dict]) -> list[Finding]:
    dns = _med([r.get("dns_ms") for r in recent])
    iloss = _med([_g(r, "internet", "loss_pct") for r in recent]) or 0
    if dns is not None and dns > 150 and iloss < 5:
        return [Finding(
            "slow_dns", "warning", "dns",
            "Websites are slow to start loading",
            f"Looking up website names takes {dns:.0f} ms (good is under 50 ms).",
            "The internet itself is fine; the name lookup is slow. On computers and phones, try setting DNS to "
            "1.1.1.1 or 9.9.9.9 (or in the Helix, if your model allows it).",
        )]
    return []


def _freq_overlaps(a: float | None, b: float | None) -> bool:
    if a is None or b is None:
        return False
    if a < 3000 and b < 3000:
        return abs(a - b) < 25          # 2.4 GHz channels are 20 MHz wide, 5 MHz apart
    return abs(a - b) < 40              # 5 GHz: same 40/80 MHz block, roughly


def _interference(recent: list[dict], cfg: Config) -> list[Finding]:
    ours = {s.lower() for s in cfg.deco.ssids}
    hints = [h.lower() for h in cfg.deco.helix_ssid_hints]
    seen: dict[str, Finding] = {}
    latest = {pid: reps[-1] for pid, reps in _by_probe(recent).items()}
    for r in latest.values():
        my_freq = _g(r, "wifi", "freq_mhz")
        for nb in r.get("neighbors") or []:
            ssid = (nb.get("ssid") or "").strip()
            sig = nb.get("signal_dbm")
            if not ssid or ssid.lower() in ours or sig is None:
                continue
            room = r.get("room") or r["probe_id"]
            if any(h in ssid.lower() for h in hints) and sig > -70:
                seen.setdefault(f"helix:{ssid}", Finding(
                    "helix_wifi_on", "serious", ssid,
                    "The Helix's own Wi-Fi is still on",
                    f"“{ssid}” is broadcasting at {sig:.0f} dBm (seen from {room}). With your Decos in "
                    "access-point mode, it competes with them on the air and pulls devices onto the wrong network.",
                    "In the Helix Fi app (or its admin page, usually 10.0.0.1), turn its Wi-Fi off on both bands. This is the #1 cause "
                    "of instability with this setup.",
                ))
            elif sig > -65 and _freq_overlaps(my_freq, nb.get("freq_mhz")):
                seen.setdefault(f"nb:{ssid}", Finding(
                    "interference", "warning", ssid,
                    f"A neighbour's network is loud on your channel",
                    f"“{ssid}” is at {sig:.0f} dBm on the same channel as your Deco (seen from {room}).",
                    "The Deco X20 picks channels by itself, so there's no setting to change. Restarting the mesh "
                    "at night makes it pick again; using 5 GHz devices helps most.",
                ))
    return list(seen.values())


def _not_roaming(recent: list[dict], cfg: Config, state: State) -> list[Finding]:
    ours = {s.lower() for s in cfg.deco.ssids}
    out = []
    for pid, reps in _by_probe(recent).items():
        r = reps[-1]
        sig = _g(r, "wifi", "signal_dbm")
        bssid = _g(r, "wifi", "bssid")
        if sig is None or sig > -72:
            continue
        better = [nb for nb in r.get("neighbors") or []
                  if (nb.get("ssid") or "").lower() in ours and nb.get("bssid") != bssid
                  and (nb.get("signal_dbm") or -999) >= sig + 10]
        if better:
            b = max(better, key=lambda n: n["signal_dbm"])
            room = r.get("room") or pid
            out.append(Finding(
                "not_roaming", "warning", pid,
                f"Devices in {room} stick to a far-away Deco",
                f"Connected at {sig:.0f} dBm while another of your Decos is right there at "
                f"{b['signal_dbm']:.0f} dBm.",
                "In the Deco app: More → Advanced → turn ON Fast Roaming and Beamforming. Older devices "
                "that still stick can be fixed by turning their Wi-Fi off and on.",
            ))
    return out


def _weak_room(hour: list[dict]) -> list[Finding]:
    out = []
    for pid, reps in _by_probe(hour).items():
        if len(reps) < 3:
            continue
        m = _med([_g(r, "wifi", "signal_dbm") for r in reps])
        if m is not None and m < -75:
            room = reps[-1].get("room") or pid
            out.append(Finding(
                "weak_room", "warning", pid,
                f"{room} is a weak spot",
                f"Signal there has averaged {m:.0f} dBm for the last hour (aim for -67 or better).",
                "Move the nearest Deco so it's no more than one wall away from this room, or put a Deco in it.",
            ))
    return out


def _chronic(state: State, day: list[dict]) -> list[Finding]:
    if len(day) < 50:
        return []
    mean = sum(r["score"] for r in day) / len(day)
    recently_rebooted = state.last_mesh_reboot and state.now - state.last_mesh_reboot < 6 * 24 * HOUR_S
    if mean < 60 and not recently_rebooted:
        return [Finding(
            "chronic", "warning", "mesh",
            "The network has been shaky all day",
            f"The average score over the last 24 h is {mean:.0f}/100.",
            "A restart of the whole mesh in the middle of the night makes it redo its channel and path choices. "
            "If the score stays low afterwards, follow the other tips on this page.",
            ProposedAction("reboot_mesh", "mesh", min_level=1, reason=f"24 h average {mean:.0f}/100"),
        )]
    return []
