"""Configuration loading (TOML, stdlib only)."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path

POLICY_LEVELS = {"alert": 0, "safe": 1, "autopilot": 2}


@dataclass
class HubConfig:
    listen_host: str = "0.0.0.0"
    listen_port: int = 8080
    db_path: str = "wifimgr.db"
    probe_token: str = "change-me"
    timezone: str = "America/Toronto"
    poll_seconds: int = 60
    retention_days: int = 30


@dataclass
class DecoConfig:
    host: str = ""
    username: str = "admin"
    password: str = ""
    ssids: list[str] = field(default_factory=list)
    helix_ssid_hints: list[str] = field(default_factory=lambda: ["videotron", "helix"])


@dataclass
class PolicyConfig:
    level: str = "safe"
    dry_run: bool = True
    quiet_start: time = time(2, 30)
    quiet_end: time = time(5, 0)
    node_cooldown_hours: float = 12
    mesh_cooldown_hours: float = 24
    max_actions_per_day: int = 3

    @property
    def level_num(self) -> int:
        return POLICY_LEVELS[self.level]


@dataclass
class Config:
    hub: HubConfig = field(default_factory=HubConfig)
    deco: DecoConfig = field(default_factory=DecoConfig)
    policy: PolicyConfig = field(default_factory=PolicyConfig)
    bssid_map: dict[str, str] = field(default_factory=dict)


def _parse_time(value: str) -> time:
    h, m = value.split(":")
    return time(int(h), int(m))


def load_config(path: str | Path | None) -> Config:
    cfg = Config()
    if not path:
        return cfg
    data = tomllib.loads(Path(path).read_text())
    for key, val in data.get("hub", {}).items():
        setattr(cfg.hub, key, val)
    for key, val in data.get("deco", {}).items():
        setattr(cfg.deco, key, val)
    for key, val in data.get("policy", {}).items():
        if key in ("quiet_start", "quiet_end"):
            val = _parse_time(val)
        setattr(cfg.policy, key, val)
    if cfg.policy.level not in POLICY_LEVELS:
        raise ValueError(f"policy.level must be one of {list(POLICY_LEVELS)}")
    cfg.bssid_map = {k.lower(): v.lower() for k, v in data.get("bssid_map", {}).items()}
    return cfg
