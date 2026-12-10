from wifimgr.macs import bssid_to_node, norm
from wifimgr.scoring import grade, score_report


def test_perfect_report_scores_100():
    r = {"wifi": {"bssid": "aa:bb:cc:dd:ee:ff", "signal_dbm": -50},
         "gateway": {"loss_pct": 0, "avg_ms": 3, "jitter_ms": 1},
         "internet": {"loss_pct": 0, "avg_ms": 15}, "dns_ms": 20, "lan_mbps": 400}
    assert score_report(r) == (100, [])


def test_disconnected_probe_scores_zero():
    assert score_report({"wifi": {}})[0] == 0


def test_internet_loss_not_double_counted_with_local_loss():
    base = {"wifi": {"bssid": "x", "signal_dbm": -50}}
    local = score_report({**base, "gateway": {"loss_pct": 10}, "internet": {"loss_pct": 10}})[0]
    assert local == 60  # 10% local loss = -40, nothing extra for the same loss upstream


def test_grades():
    assert [grade(s) for s in (95, 70, 45, 10, None)] == ["good", "warning", "serious", "critical", "unknown"]


def test_bssid_maps_to_nearest_node():
    nodes = ["0c:ef:15:a0:10:00", "0c:ef:15:a0:20:00"]
    assert bssid_to_node("0c:ef:15:a0:20:02", nodes) == "0c:ef:15:a0:20:00"
    assert bssid_to_node("0e:ef:15:a0:10:03", nodes) == "0c:ef:15:a0:10:00"   # locally-administered bit set
    assert bssid_to_node("11:22:33:44:55:66", nodes) is None
    assert bssid_to_node("11:22:33:44:55:66", nodes, {"11:22:33:44:55:66": "0C-EF-15-A0-20-00"}) == nodes[1]
    assert norm("0C-EF-15-A0-20-00") == "0c:ef:15:a0:20:00"
