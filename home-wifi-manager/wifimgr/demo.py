"""A fake house with fake problems, so you can see the dashboard before buying any hardware.

Run: wifimgr-hub --demo   (then open http://localhost:8080)
"""
from __future__ import annotations

import random
import time

from .config import Config
from .db import DB
from .deco import FakeDeco

NODES = [
    {"mac": "0c:ef:15:a0:10:00", "name": "Salon", "role": "master", "model": "X20", "status": "connected",
     "signal_5g": None, "signal_2g": None},
    {"mac": "0c:ef:15:a0:20:00", "name": "Bureau", "role": "slave", "model": "X20", "status": "connected",
     "signal_5g": -61, "signal_2g": -55},
    {"mac": "0c:ef:15:a0:30:00", "name": "Sous-sol", "role": "slave", "model": "X20", "status": "connected",
     "signal_5g": -77, "signal_2g": -66},
    {"mac": "0c:ef:15:a0:40:00", "name": "Chambre", "role": "slave", "model": "X20", "status": "connected",
     "signal_5g": -63, "signal_2g": -57},
]
SSID = "Maison"


def _bssid(node: int) -> str:
    return NODES[node]["mac"][:-2] + "02"


def _report(rng: random.Random, probe: str, room: str, node: int, sig: float, *, gw_loss=0.0, jitter=2.0,
            inet_loss=0.0, lan=300.0, dns=25.0, neighbors=None, ts: float) -> dict:
    j = lambda v, s: v + rng.uniform(-s, s)  # noqa: E731
    return {
        "probe_id": probe, "room": room, "ts": ts,
        "wifi": {"ssid": SSID, "bssid": _bssid(node), "freq_mhz": 5180 if node % 2 == 0 else 5745,
                 "signal_dbm": round(j(sig, 2)), "tx_bitrate_mbps": max(20, round(j(lan * 1.8, 30)))},
        "gateway": {"loss_pct": gw_loss, "avg_ms": round(j(3 + jitter, 1), 1), "jitter_ms": round(j(jitter, 1), 1)},
        "internet": {"loss_pct": inet_loss, "avg_ms": round(j(14 + jitter, 3), 1), "jitter_ms": round(j(jitter, 1), 1)},
        "dns_ms": round(j(dns, 8)), "lan_mbps": round(max(5, j(lan, lan * 0.1))),
        "wan_mbps": None, "neighbors": neighbors or [],
    }


def build_demo(seed: int = 7) -> tuple[Config, DB, FakeDeco]:
    from .hub import Hub, Report

    rng = random.Random(seed)
    cfg = Config()
    cfg.hub.listen_host = "127.0.0.1"
    cfg.hub.probe_token = "demo"
    cfg.deco.ssids = [SSID]
    cfg.policy.dry_run = False      # FakeDeco: nothing real gets restarted
    db = DB(":memory:")
    deco = FakeDeco([dict(n) for n in NODES])
    hub = Hub(cfg, db, deco)

    now = time.time()
    start = now - 24 * 3600
    helix = {"ssid": "VIDEOTRON-2F4A", "bssid": "a8:4e:3f:00:00:01", "freq_mhz": 5180, "signal_dbm": -49}
    t = start
    while t <= now:
        ago = now - t
        outage = 8.5 * 3600 <= ago <= 9 * 3600
        office_sick = ago <= 40 * 60
        il = 100.0 if outage else 0.0
        reps = [
            _report(rng, "salon", "Living room", 0, -52, inet_loss=il, lan=420, neighbors=[helix], ts=t),
            _report(rng, "bureau", "Office", 1, -58, inet_loss=il, lan=60 if office_sick else 280,
                    gw_loss=rng.choice([10, 15, 20]) if office_sick else 0,
                    jitter=45 if office_sick else 3, ts=t),
            _report(rng, "sous-sol", "Basement", 2, -69, inet_loss=il, lan=70, jitter=8, ts=t),
        ]
        if ago <= 15 * 60:   # bedroom laptop stuck on the living-room Deco
            reps.append(_report(rng, "chambre", "Bedroom", 0, -74, inet_loss=il, lan=90, ts=t, neighbors=[
                {"ssid": SSID, "bssid": _bssid(3), "freq_mhz": 5180, "signal_dbm": -53}]))
        else:
            reps.append(_report(rng, "chambre", "Bedroom", 3, -57, inet_loss=il, lan=310, ts=t))
        for r in reps:
            hub.ingest(Report(**r), t)
        hub.tick(t)
        t += 300
    hub.tick(now)
    return cfg, db, deco
