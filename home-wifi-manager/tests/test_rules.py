from wifimgr.config import Config
from wifimgr.rules import State, evaluate

NOW = 1_800_000_000.0
MASTER, SAT = "0c:ef:15:a0:10:00", "0c:ef:15:a0:20:00"


def cfg():
    c = Config()
    c.deco.ssids = ["Maison"]
    return c


def rep(probe, node, score, ago, gw_loss=0, inet_loss=0, jitter=2, sig=-55, neighbors=None, freq=5180):
    return {"probe_id": probe, "room": probe.title(), "node_mac": node, "score": score, "ts": NOW - ago,
            "wifi": {"ssid": "Maison", "bssid": node[:-2] + "02", "signal_dbm": sig, "freq_mhz": freq},
            "gateway": {"loss_pct": gw_loss, "jitter_ms": jitter, "avg_ms": 3},
            "internet": {"loss_pct": inet_loss}, "dns_ms": 20, "neighbors": neighbors or []}


def codes(findings):
    return {f.code for f in findings}


def test_isp_outage_detected_and_not_blamed_on_wifi():
    reports = [rep(p, MASTER, 70, a, inet_loss=100) for p in ("a", "b") for a in (60, 360)]
    f = evaluate(State(NOW, reports, []), cfg())
    assert codes(f) == {"isp_outage"}
    assert f[0].action is None  # restarting Decos won't fix Vidéotron


def test_single_sick_node_gets_a_node_restart():
    reports = [rep("office", SAT, 35, a, gw_loss=15, jitter=40) for a in (60, 360, 660)]
    reports += [rep("salon", MASTER, 95, a) for a in (60, 360)]
    f = [x for x in evaluate(State(NOW, reports, [], node_names={SAT: "Bureau"}), cfg()) if x.code == "node_degraded"]
    assert len(f) == 1 and f[0].target == SAT
    assert f[0].action.kind == "reboot_node" and f[0].action.min_level == 1


def test_weak_signal_alone_is_not_a_node_fault():
    reports = [rep("office", SAT, 45, a, sig=-80) for a in (60, 360)]
    assert "node_degraded" not in codes(evaluate(State(NOW, reports, []), cfg()))


def test_two_sick_nodes_means_mesh_restart():
    reports = [rep("a", SAT, 30, a, gw_loss=20) for a in (60, 360)]
    reports += [rep("b", MASTER, 30, a, gw_loss=20) for a in (60, 360)]
    f = evaluate(State(NOW, reports, []), cfg())
    assert "mesh_degraded" in codes(f) and "node_degraded" not in codes(f)


def test_helix_wifi_flagged():
    nb = [{"ssid": "VIDEOTRON-2F4A", "bssid": "a8:4e:3f:00:00:01", "freq_mhz": 2437, "signal_dbm": -50}]
    f = evaluate(State(NOW, [rep("salon", MASTER, 95, 60, neighbors=nb)], []), cfg())
    assert "helix_wifi_on" in codes(f)


def test_sticky_client_flagged():
    nb = [{"ssid": "Maison", "bssid": "0c:ef:15:a0:40:02", "freq_mhz": 5180, "signal_dbm": -52}]
    f = evaluate(State(NOW, [rep("chambre", MASTER, 75, 60, sig=-75, neighbors=nb)], []), cfg())
    assert "not_roaming" in codes(f)


def test_node_offline_needs_ten_minutes_and_autopilot():
    hist = [(NOW - a, [{"mac": MASTER, "status": "connected"}]) for a in (600, 300, 0)]
    f = evaluate(State(NOW, [], hist, known_node_macs={MASTER, SAT}), cfg())
    off = [x for x in f if x.code == "node_offline"]
    assert len(off) == 1 and off[0].target == SAT and off[0].action.min_level == 2
    short = hist[-2:]
    assert "node_offline" not in codes(evaluate(State(NOW, [], short, known_node_macs={MASTER, SAT}), cfg()))


def test_silent_probe():
    f = evaluate(State(NOW, [rep("garage", MASTER, 90, 3600)], []), cfg())
    assert "probe_silent" in codes(f)
