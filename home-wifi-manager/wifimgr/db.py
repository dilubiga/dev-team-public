"""SQLite storage. Small, boring, durable."""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
  id INTEGER PRIMARY KEY, ts REAL NOT NULL, probe_id TEXT NOT NULL, room TEXT,
  node_mac TEXT, score INTEGER NOT NULL, reasons TEXT NOT NULL, data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS reports_ts ON reports(ts);
CREATE TABLE IF NOT EXISTS node_snapshots (id INTEGER PRIMARY KEY, ts REAL NOT NULL, data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS node_snapshots_ts ON node_snapshots(ts);
CREATE TABLE IF NOT EXISTS known_nodes (mac TEXT PRIMARY KEY, name TEXT, role TEXT, last_seen REAL);
CREATE TABLE IF NOT EXISTS findings (
  id INTEGER PRIMARY KEY, key TEXT NOT NULL, code TEXT, severity TEXT, target TEXT, title TEXT,
  detail TEXT, recommendation TEXT, first_seen REAL, last_seen REAL, resolved_at REAL);
CREATE INDEX IF NOT EXISTS findings_open ON findings(key, resolved_at);
CREATE TABLE IF NOT EXISTS actions (
  id INTEGER PRIMARY KEY, created_at REAL, kind TEXT, target TEXT, reason TEXT, finding_key TEXT,
  urgent INTEGER, scheduled_at REAL, status TEXT, executed_at REAL, result TEXT,
  score_before REAL, score_after REAL);
CREATE TABLE IF NOT EXISTS outages (id INTEGER PRIMARY KEY, kind TEXT, start REAL, end REAL);
"""


class DB:
    def __init__(self, path: str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.conn.executescript(SCHEMA)
            self.conn.commit()

    def q(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(sql, args).fetchall()

    def x(self, sql: str, args: tuple = ()) -> int:
        with self.lock:
            cur = self.conn.execute(sql, args)
            self.conn.commit()
            return cur.lastrowid

    # --- reports ---
    def add_report(self, ts: float, probe_id: str, room: str | None, node_mac: str | None,
                   score: int, reasons: list[str], data: dict) -> None:
        self.x("INSERT INTO reports(ts,probe_id,room,node_mac,score,reasons,data) VALUES(?,?,?,?,?,?,?)",
               (ts, probe_id, room, node_mac, score, json.dumps(reasons), json.dumps(data)))

    def reports_since(self, since: float) -> list[dict[str, Any]]:
        out = []
        for row in self.q("SELECT * FROM reports WHERE ts>=? ORDER BY ts", (since,)):
            d = json.loads(row["data"])
            d.update(ts=row["ts"], probe_id=row["probe_id"], room=row["room"], node_mac=row["node_mac"],
                     score=row["score"], reasons=json.loads(row["reasons"]))
            out.append(d)
        return out

    def mean_score_between(self, a: float, b: float) -> float | None:
        row = self.q("SELECT AVG(score) s, COUNT(*) n FROM reports WHERE ts>=? AND ts<?", (a, b))[0]
        return row["s"] if row["n"] else None

    # --- nodes ---
    def add_node_snapshot(self, ts: float, nodes: list[dict]) -> None:
        self.x("INSERT INTO node_snapshots(ts,data) VALUES(?,?)", (ts, json.dumps(nodes)))
        for n in nodes:
            self.x("INSERT INTO known_nodes(mac,name,role,last_seen) VALUES(?,?,?,?) "
                   "ON CONFLICT(mac) DO UPDATE SET name=excluded.name, role=excluded.role, "
                   "last_seen=excluded.last_seen", (n["mac"], n.get("name"), n.get("role"), ts))

    def node_history(self, since: float) -> list[tuple[float, list[dict]]]:
        return [(r["ts"], json.loads(r["data"]))
                for r in self.q("SELECT * FROM node_snapshots WHERE ts>=? ORDER BY ts", (since,))]

    def known_nodes(self) -> list[dict]:
        return [dict(r) for r in self.q("SELECT * FROM known_nodes ORDER BY role DESC, name")]

    # --- findings ---
    def sync_findings(self, now: float, findings: list) -> None:
        open_rows = {r["key"]: r for r in self.q("SELECT * FROM findings WHERE resolved_at IS NULL")}
        current = {f.key for f in findings}
        for f in findings:
            if f.key in open_rows:
                self.x("UPDATE findings SET severity=?,title=?,detail=?,recommendation=?,last_seen=? WHERE id=?",
                       (f.severity, f.title, f.detail, f.recommendation, now, open_rows[f.key]["id"]))
            else:
                self.x("INSERT INTO findings(key,code,severity,target,title,detail,recommendation,first_seen,"
                       "last_seen) VALUES(?,?,?,?,?,?,?,?,?)",
                       (f.key, f.code, f.severity, f.target, f.title, f.detail, f.recommendation, now, now))
        for key, row in open_rows.items():
            if key not in current:
                self.x("UPDATE findings SET resolved_at=? WHERE id=?", (now, row["id"]))

    def open_findings(self) -> list[dict]:
        return [dict(r) for r in self.q("SELECT * FROM findings WHERE resolved_at IS NULL")]

    def resolved_findings(self, since: float) -> list[dict]:
        return [dict(r) for r in self.q(
            "SELECT * FROM findings WHERE resolved_at>=? ORDER BY resolved_at DESC LIMIT 20", (since,))]

    # --- actions ---
    def actions(self, where: str = "1=1", args: tuple = (), limit: int = 50) -> list[dict]:
        return [dict(r) for r in self.q(
            f"SELECT * FROM actions WHERE {where} ORDER BY created_at DESC LIMIT {int(limit)}", args)]

    # --- outages ---
    def open_outage(self, kind: str) -> dict | None:
        rows = self.q("SELECT * FROM outages WHERE kind=? AND end IS NULL", (kind,))
        return dict(rows[0]) if rows else None

    def outages(self, since: float) -> list[dict]:
        return [dict(r) for r in self.q(
            "SELECT * FROM outages WHERE end IS NULL OR end>=? ORDER BY start DESC", (since,))]

    def prune(self, before: float) -> None:
        for sql in ("DELETE FROM reports WHERE ts<?", "DELETE FROM node_snapshots WHERE ts<?",
                    "DELETE FROM findings WHERE resolved_at<?", "DELETE FROM actions WHERE created_at<?",
                    "DELETE FROM outages WHERE end<?"):
            self.x(sql, (before,))
