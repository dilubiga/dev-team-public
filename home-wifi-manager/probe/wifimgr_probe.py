#!/usr/bin/env python3
"""Room sensor for Home Wi-Fi Manager. Python 3 standard library only.

Runs on a Raspberry Pi Zero 2 W (or any Linux box with Wi-Fi) left in a room.
Every few minutes it measures what a phone in that room would experience and
sends it to the hub:
  - which Deco it's on, signal strength, link speed     (iw)
  - lag / packet loss to the Helix and to the internet  (ping)
  - DNS lookup time
  - local speed (download from the hub)
  - nearby networks, every 15 min                       (iw scan, needs root)
  - internet speed, every few hours (optional)

Usage:
  sudo python3 wifimgr_probe.py --hub http://192.168.0.20:8080 --token SECRET \
       --id bureau --room "Office"
"""
from __future__ import annotations

import argparse
import json
import random
import re
import socket
import subprocess
import time
import urllib.request
from typing import Any

DNS_NAMES = ["www.google.com", "www.videotron.com", "www.wikipedia.org", "www.cloudflare.com",
             "www.netflix.com", "www.amazon.ca", "www.lapresse.ca", "www.youtube.com"]


def run(cmd: list[str], timeout: float = 30) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


# --- parsers (pure, unit-tested) -------------------------------------------

def parse_iw_link(text: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if m := re.search(r"Connected to ([0-9a-fA-F:]{17})", text):
        out["bssid"] = m.group(1).lower()
    if m := re.search(r"^\s*SSID: (.*)$", text, re.M):
        out["ssid"] = m.group(1).strip()
    if m := re.search(r"freq: ([\d.]+)", text):
        out["freq_mhz"] = float(m.group(1))
    if m := re.search(r"signal: (-?\d+)", text):
        out["signal_dbm"] = float(m.group(1))
    if m := re.search(r"tx bitrate: ([\d.]+) MBit/s", text):
        out["tx_bitrate_mbps"] = float(m.group(1))
    return out


def parse_iw_scan(text: str) -> list[dict[str, Any]]:
    nets: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for line in text.splitlines():
        if m := re.match(r"^BSS ([0-9a-fA-F:]{17})", line):
            cur = {"bssid": m.group(1).lower()}
            nets.append(cur)
        elif cur is not None:
            s = line.strip()
            if m := re.match(r"freq: ([\d.]+)", s):
                cur["freq_mhz"] = float(m.group(1))
            elif m := re.match(r"signal: (-?[\d.]+) dBm", s):
                cur["signal_dbm"] = float(m.group(1))
            elif s.startswith("SSID:"):
                cur["ssid"] = s[5:].strip()
    return nets


def parse_ping(text: str) -> dict[str, Any]:
    out: dict[str, Any] = {"loss_pct": 100.0, "avg_ms": None, "jitter_ms": None}
    if m := re.search(r"([\d.]+)% packet loss", text):
        out["loss_pct"] = float(m.group(1))
    if m := re.search(r"= [\d.]+/([\d.]+)/[\d.]+/([\d.]+) ms", text):
        out["avg_ms"], out["jitter_ms"] = float(m.group(1)), float(m.group(2))
    return out


def parse_default_gateway(text: str) -> str | None:
    m = re.search(r"default via (\S+)", text)
    return m.group(1) if m else None


# --- measurements ------------------------------------------------------------

def ping(host: str, count: int = 20) -> dict[str, Any]:
    return parse_ping(run(["ping", "-n", "-q", "-c", str(count), "-i", "0.2", "-W", "1", host], timeout=count + 10))


def dns_time() -> float | None:
    name = random.choice(DNS_NAMES)
    t = time.monotonic()
    try:
        socket.getaddrinfo(name, 443)
    except OSError:
        return None
    return round((time.monotonic() - t) * 1000, 1)


def download_mbps(url: str, headers: dict[str, str], timeout: float = 60) -> float | None:
    req = urllib.request.Request(url, headers=headers)
    t = time.monotonic()
    total = 0
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            while chunk := resp.read(1 << 16):
                total += len(chunk)
    except OSError:
        return None
    dt = time.monotonic() - t
    return round(total * 8 / dt / 1e6, 1) if dt > 0 and total else None


class Probe:
    def __init__(self, a: argparse.Namespace):
        self.a = a
        self.headers = {"X-Probe-Token": a.token}
        self.last_scan = 0.0
        self.last_wan = 0.0
        self.backlog: list[dict] = []

    def measure(self) -> dict[str, Any]:
        now = time.time()
        rep: dict[str, Any] = {"probe_id": self.a.id, "room": self.a.room, "ts": now}
        rep["wifi"] = parse_iw_link(run(["iw", "dev", self.a.iface, "link"]))
        gw = parse_default_gateway(run(["ip", "route", "show", "default"]))
        rep["gateway"] = ping(gw) if gw else {"loss_pct": 100.0}
        rep["internet"] = ping(self.a.internet_host)
        rep["dns_ms"] = dns_time()
        rep["lan_mbps"] = download_mbps(f"{self.a.hub}/api/blob?mb={self.a.lan_mb}", self.headers)
        if now - self.last_scan >= self.a.scan_every:
            rep["neighbors"] = parse_iw_scan(run(["iw", "dev", self.a.iface, "scan"], timeout=20))
            if rep["neighbors"]:
                self.last_scan = now
        if self.a.wan_every and now - self.last_wan >= self.a.wan_every:
            rep["wan_mbps"] = download_mbps(
                f"https://speed.cloudflare.com/__down?bytes={self.a.wan_mb * 1_000_000}", {})
            self.last_wan = now
        return rep

    def send(self, rep: dict) -> None:
        self.backlog = (self.backlog + [rep])[-24:]   # keep ~2 h of reports if the hub is unreachable
        while self.backlog:
            body = json.dumps(self.backlog[0]).encode()
            req = urllib.request.Request(f"{self.a.hub}/api/report", data=body, method="POST",
                                         headers={**self.headers, "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=15) as resp:
                    print(time.strftime("%H:%M:%S"), "sent, score", json.load(resp).get("score"), flush=True)
            except OSError as e:
                print(time.strftime("%H:%M:%S"), "hub unreachable, will retry:", e, flush=True)
                return
            self.backlog.pop(0)

    def loop(self) -> None:
        while True:
            started = time.monotonic()
            try:
                self.send(self.measure())
            except Exception as e:  # noqa: BLE001 - a sensor must never die
                print("measurement failed:", e, flush=True)
            if self.a.once:
                return
            time.sleep(max(5, self.a.interval - (time.monotonic() - started)))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--hub", required=True, help="hub URL, e.g. http://192.168.0.20:8080")
    ap.add_argument("--token", required=True)
    ap.add_argument("--id", required=True, help="short id, e.g. bureau")
    ap.add_argument("--room", required=True, help='display name, e.g. "Office"')
    ap.add_argument("--iface", default="wlan0")
    ap.add_argument("--interval", type=int, default=300, help="seconds between measurements")
    ap.add_argument("--internet-host", default="1.1.1.1")
    ap.add_argument("--lan-mb", type=int, default=20, help="MB downloaded from the hub per local speed test")
    ap.add_argument("--scan-every", type=int, default=900)
    ap.add_argument("--wan-every", type=int, default=3 * 3600, help="seconds between internet speed tests, 0=off")
    ap.add_argument("--wan-mb", type=int, default=25)
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args()
    a.hub = a.hub.rstrip("/")
    Probe(a).loop()


if __name__ == "__main__":
    main()
