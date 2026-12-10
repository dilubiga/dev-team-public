from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from wifimgr.actions import Executor, next_quiet_time
from wifimgr.config import Config
from wifimgr.db import DB
from wifimgr.deco import FakeDeco
from wifimgr.hub import create_app
from wifimgr.rules import Finding, ProposedAction

TZ = ZoneInfo("America/Toronto")
MAC = "0c:ef:15:a0:20:00"


def at(h, m=0):
    return datetime(2026, 12, 10, h, m, tzinfo=TZ).timestamp()


def finding(urgent=False, level=1, kind="reboot_node", target=MAC, repeat=0):
    return Finding("node_degraded", "serious", target, "t", "d", "r",
                   ProposedAction(kind, target, level, urgent, "why", repeat_after_h=repeat))


def setup(level="safe", dry=False):
    cfg = Config()
    cfg.policy.level, cfg.policy.dry_run = level, dry
    db, deco = DB(":memory:"), FakeDeco([])
    return cfg, db, deco, Executor(db, cfg, deco)


def test_quiet_window():
    cfg = Config()
    assert next_quiet_time(at(3), cfg) == at(3)
    assert next_quiet_time(at(14), cfg) == datetime(2026, 12, 11, 2, 30, tzinfo=TZ).timestamp()


def test_non_urgent_fix_waits_for_quiet_hours_then_runs_once():
    cfg, db, deco, ex = setup()
    f = finding()
    ex.consider(f, at(14))
    ex.run_due(at(14), {f.key})
    assert deco.calls == []
    night = datetime(2026, 12, 11, 2, 31, tzinfo=TZ).timestamp()
    ex.run_due(night, {f.key})
    assert deco.calls == [("reboot_node", MAC)]
    # still broken a minute later: cooldown stops a second restart, and nothing piles up
    for i in range(1, 30):
        ex.consider(f, night + 60 * i)
        ex.run_due(night + 60 * i, {f.key})
    assert deco.calls == [("reboot_node", MAC)]
    assert len(db.actions()) == 1


def test_urgent_runs_now():
    cfg, db, deco, ex = setup()
    f = finding(urgent=True)
    ex.consider(f, at(14))
    ex.run_due(at(14), {f.key})
    assert deco.calls == [("reboot_node", MAC)]


def test_alert_policy_never_acts_and_autopilot_gate():
    cfg, db, deco, ex = setup(level="alert")
    ex.consider(finding(urgent=True), at(14))
    assert db.actions() == []
    cfg, db, deco, ex = setup(level="safe")
    ex.consider(finding(urgent=True, level=2, kind="reboot_mesh", target="mesh"), at(14))
    assert db.actions() == []


def test_problem_gone_by_itself_cancels_fix():
    cfg, db, deco, ex = setup()
    f = finding(urgent=True)
    ex.consider(f, at(14))
    ex.run_due(at(14), set())
    assert deco.calls == [] and db.actions()[0]["status"] == "cancelled"


def test_dry_run_logs_but_does_not_touch():
    cfg, db, deco, ex = setup(dry=True)
    f = finding(urgent=True)
    ex.consider(f, at(14))
    ex.run_due(at(14), {f.key})
    assert deco.calls == [] and db.actions()[0]["status"] == "dry-run"


def test_daily_cap():
    cfg, db, deco, ex = setup()
    cfg.policy.max_actions_per_day = 1
    a, b = finding(urgent=True), finding(urgent=True, target="0c:ef:15:a0:30:00")
    for f in (a, b):
        ex.consider(f, at(14))
    ex.run_due(at(14), {a.key, b.key})
    assert len(deco.calls) == 1


def test_api_requires_token_and_ingests():
    cfg = Config()
    cfg.hub.probe_token = "s3cret"
    app = create_app(cfg, DB(":memory:"), FakeDeco([{"mac": MAC, "name": "Bureau", "role": "master",
                                                      "status": "connected"}]), run_loop=False)
    c = TestClient(app)
    body = {"probe_id": "bureau", "room": "Office", "wifi": {"bssid": MAC[:-2] + "02", "signal_dbm": -55},
            "gateway": {"loss_pct": 0}, "internet": {"loss_pct": 0}}
    assert c.post("/api/report", json=body).status_code == 401
    app.state.hub.tick()   # learn the Deco units first
    r = c.post("/api/report", json=body, headers={"X-Probe-Token": "s3cret"})
    assert r.status_code == 200 and r.json()["node"] == MAC
    s = c.get("/api/summary").json()
    assert s["probes"][0]["node_name"] == "Bureau"
    assert c.get("/").status_code == 200
    assert len(c.get("/api/blob?mb=1", headers={"X-Probe-Token": "s3cret"}).content) == 1 << 20
