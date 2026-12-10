from wifimgr_probe import parse_default_gateway, parse_iw_link, parse_iw_scan, parse_ping

IW_LINK = """Connected to 0e:ef:15:a0:20:02 (on wlan0)
\tSSID: Maison
\tfreq: 5180
\tRX: 1234 bytes (10 packets)
\tsignal: -61 dBm
\trx bitrate: 390.0 MBit/s VHT-MCS 8 80MHz short GI VHT-NSS 1
\ttx bitrate: 433.3 MBit/s VHT-MCS 9 80MHz short GI VHT-NSS 1
"""

IW_SCAN = """BSS 0e:ef:15:a0:20:02(on wlan0) -- associated
\tfreq: 5180.0
\tsignal: -61.00 dBm
\tSSID: Maison
BSS a8:4e:3f:00:00:01(on wlan0)
\tfreq: 2437
\tsignal: -49.00 dBm
\tSSID: VIDEOTRON-2F4A
"""

PING = """--- 192.168.0.1 ping statistics ---
20 packets transmitted, 19 received, 5% packet loss, time 3805ms
rtt min/avg/max/mdev = 1.912/4.330/18.201/3.410 ms
"""


def test_iw_link():
    assert parse_iw_link(IW_LINK) == {"bssid": "0e:ef:15:a0:20:02", "ssid": "Maison", "freq_mhz": 5180.0,
                                      "signal_dbm": -61.0, "tx_bitrate_mbps": 433.3}
    assert parse_iw_link("Not connected.") == {}


def test_iw_scan():
    nets = parse_iw_scan(IW_SCAN)
    assert [n["ssid"] for n in nets] == ["Maison", "VIDEOTRON-2F4A"]
    assert nets[1] == {"bssid": "a8:4e:3f:00:00:01", "freq_mhz": 2437.0, "signal_dbm": -49.0,
                       "ssid": "VIDEOTRON-2F4A"}


def test_ping():
    assert parse_ping(PING) == {"loss_pct": 5.0, "avg_ms": 4.33, "jitter_ms": 3.41}
    assert parse_ping("")["loss_pct"] == 100.0


def test_gateway():
    assert parse_default_gateway("default via 192.168.0.1 dev wlan0 proto dhcp") == "192.168.0.1"
