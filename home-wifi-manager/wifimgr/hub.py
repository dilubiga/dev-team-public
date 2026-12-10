"""The hub: receives room reports, polls the Decos, diagnoses, fixes, serves the dashboard."""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import os
import secrets
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from .actions import Executor
from .config import Config, load_config
from .db import DB
from .deco import DecoController, RealDeco
from .macs import bssid_to_node
from .rules import Finding, State, evaluate
from .scoring import grade, score_report

log = logging.getLogger("wifimgr")
STATIC = Path(__file__).parent / "static"


class WifiLink(BaseModel):
    ssid: str | None = None
    bssid: str | None = None
    freq_mhz: float | None = None
    signal_dbm: float | None = None
    tx_bitrate_mbps: float | None = None


class PingStats(BaseModel):
    loss_pct: float | None = None
    avg_ms: float | None = None
    jitter_ms: float | None = None


class Neighbor(BaseModel):
    ssid: str | None = None
    bssid: str | None = None
    freq_mhz: float | None = None
    signal_dbm: float | None = None


class Report(BaseModel):
    probe_id: str = Field(max_length=64)
    room: str | None = Field(default=None, max_length=64)
    ts: float | None = None
    wifi: WifiLink = WifiLink()
    gateway: PingStats = PingStats()
    internet: PingStats = PingStats()
    dns_ms: float | None = None
    lan_mbps: float | None = None
    wan_mbps: float | None = None
    neighbors: list[Neighbor] = Field(default_factory=list, max_length=200)


class Hub:
    def __init__(self, cfg: Config, db: DB, deco: DecoController | None):
        self.cfg, self.db, self.deco = cfg, db, deco
        self.executor = Executor(db, cfg, deco)
        self.deco_error: str | None = None
        self.last_tick: float | None = None

    def ingest(self, rep: Report, now: float) -> dict:
        data = rep.model_dump()
        ts = min(rep.ts or now, now)
        node_macs = [n["mac"] for n in self.db.known_nodes()]
        node = bssid_to_node(rep.wifi.bssid, node_macs, self.cfg.bssid_map)
        score, reasons = score_report(data)
        self.db.add_report(ts, rep.probe_id, rep.room, node, score, reasons, data)
        return {"score": score, "node": node}

    def poll_deco(self, now: float) -> None:
        if self.deco is None:
            return
        try:
            nodes = self.deco.mesh_nodes()
            self.db.add_node_snapshot(now, nodes)
            self.deco_error = None
        except Exception as e:  # noqa: BLE001
            self.deco_error = f"{type(e).__name__}: {e}"
            log.warning("Deco poll failed: %s", self.deco_error)
            self.db.add_node_snapshot(now, [])

    def state(self, now: float) -> State:
        known = self.db.known_nodes()
        return State(
            now=now,
            reports=self.db.reports_since(now - 86400),
            node_history=self.db.node_history(now - 10.5 * 60),
            known_node_macs={n["mac"] for n in known},
            node_names={n["mac"]: n["name"] for n in known if n["name"]},
            last_mesh_reboot=self.executor.last_mesh_reboot(),
        )

    def tick(self, now: float | None = None) -> list[Finding]:
        now = now or time.time()
        self.poll_deco(now)
        findings = evaluate(self.state(now), self.cfg)
        if self.deco is not None and self.deco_error:
            findings.append(Finding(
                "deco_unreachable", "warning", "deco", "Can't talk to the main Deco",
                self.deco_error,
                "Check [deco] host/password in the config, and that the main Deco's IP is reserved in the Helix.",
            ))
        self.db.sync_findings(now, findings)
        for f in findings:
            self.executor.consider(f, now)
        self.executor.run_due(now, {f.key for f in findings})
        self._track_outages(now, findings)
        self.db.prune(now - self.cfg.hub.retention_days * 86400)
        self.last_tick = now
        return findings

    def _track_outages(self, now: float, findings: list[Finding]) -> None:
        for kind, codes in (("internet", {"isp_outage"}), ("wifi", {"mesh_degraded", "node_offline"})):
            active = any(f.code in codes for f in findings)
            open_ = self.db.open_outage(kind)
            if active and not open_:
                self.db.x("INSERT INTO outages(kind,start) VALUES(?,?)", (kind, now))
            elif open_ and not active:
                self.db.x("UPDATE outages SET end=? WHERE id=?", (now, open_["id"]))

    def summary(self, now: float | None = None) -> dict[str, Any]:
        now = now or time.time()
        day = self.db.reports_since(now - 86400)
        probes: dict[str, dict] = {}
        for r in day:
            p = probes.setdefault(r["probe_id"], {"probe_id": r["probe_id"], "series": []})
            p["series"].append([round(r["ts"]), r["score"]])
            p["latest"] = r
            p["room"] = r.get("room") or r["probe_id"]
        known = {n["mac"]: n for n in self.db.known_nodes()}
        hist = self.db.node_history(now - 3 * 60)
        live = hist[-1][1] if hist else []
        nodes = []
        for mac, k in known.items():
            n = next((x for x in live if x["mac"] == mac), None)
            nodes.append({**k, **(n or {}), "online": bool(n and n.get("status") in (None, "connected")),
                          "rooms": sorted(p["room"] for p in probes.values()
                                          if p["latest"].get("node_mac") == mac
                                          and now - p["latest"]["ts"] < 900)})
        for p in probes.values():
            lt = p["latest"]
            p["stale"] = now - lt["ts"] > 900
            p["grade"] = "unknown" if p["stale"] else grade(lt["score"])
            p["node_name"] = (known.get(lt.get("node_mac")) or {}).get("name")
            p["latest"] = {k: lt.get(k) for k in ("ts", "score", "reasons", "wifi", "gateway", "internet",
                                                   "dns_ms", "lan_mbps", "wan_mbps")}
        fresh = [p["latest"]["score"] for p in probes.values() if not p["stale"]]
        overall = round(sum(fresh) / len(fresh)) if fresh else None
        sev = {"critical": 0, "serious": 1, "warning": 2, "info": 3}
        return {
            "now": now,
            "policy": {"level": self.cfg.policy.level, "dry_run": self.cfg.policy.dry_run,
                       "quiet": f"{self.cfg.policy.quiet_start:%H:%M}–{self.cfg.policy.quiet_end:%H:%M}"},
            "overall": {"score": overall, "grade": grade(overall)},
            "probes": sorted(probes.values(), key=lambda p: p["room"]),
            "nodes": nodes,
            "findings": sorted(self.db.open_findings(), key=lambda f: (sev.get(f["severity"], 9), f["first_seen"])),
            "resolved": self.db.resolved_findings(now - 7 * 86400),
            "actions": self.db.actions(limit=30),
            "outages": self.db.outages(now - 30 * 86400),
            "deco_error": self.deco_error,
            "last_tick": self.last_tick,
        }


def create_app(cfg: Config, db: DB, deco: DecoController | None, run_loop: bool = True) -> FastAPI:
    hub = Hub(cfg, db, deco)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        task = None
        if run_loop:
            async def loop():
                while True:
                    try:
                        await asyncio.to_thread(hub.tick)
                    except Exception:  # noqa: BLE001
                        log.exception("tick failed")
                    await asyncio.sleep(cfg.hub.poll_seconds)
            task = asyncio.create_task(loop())
        yield
        if task:
            task.cancel()

    app = FastAPI(title="Home Wi-Fi Manager", lifespan=lifespan)
    app.state.hub = hub

    def check_token(token: str | None) -> None:
        if not token or not secrets.compare_digest(token, cfg.hub.probe_token):
            raise HTTPException(401, "bad probe token")

    @app.post("/api/report")
    def post_report(rep: Report, x_probe_token: str | None = Header(default=None)):
        check_token(x_probe_token)
        return hub.ingest(rep, time.time())

    @app.get("/api/blob")
    def blob(mb: int = 20, x_probe_token: str | None = Header(default=None)):
        """Bytes for the probes' local speed test."""
        check_token(x_probe_token)
        mb = max(1, min(mb, 100))
        chunk = os.urandom(1 << 20)
        return StreamingResponse((chunk for _ in range(mb)), media_type="application/octet-stream")

    @app.get("/api/summary")
    def summary():
        return hub.summary()

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    return app


def main() -> None:
    ap = argparse.ArgumentParser(description="Home Wi-Fi Manager hub")
    ap.add_argument("-c", "--config", default=os.environ.get("WIFIMGR_CONFIG", "/etc/wifimgr/config.toml"))
    ap.add_argument("--demo", action="store_true", help="fake house with fake problems, no real Deco touched")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    import uvicorn
    if args.demo:
        from .demo import build_demo
        cfg, db, deco = build_demo()
        app = create_app(cfg, db, deco, run_loop=False)
        app.state.hub.tick()
    else:
        cfg = load_config(args.config)
        if cfg.hub.probe_token in ("", "change-me"):
            raise SystemExit("Set hub.probe_token in the config to a long random string first.")
        deco = RealDeco(cfg.deco.host, cfg.deco.password, cfg.deco.username) if cfg.deco.host else None
        app = create_app(cfg, DB(cfg.hub.db_path), deco)
    uvicorn.run(app, host=cfg.hub.listen_host, port=cfg.hub.listen_port)


if __name__ == "__main__":
    main()
