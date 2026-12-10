"""The fixer: decides whether, when and how a proposed fix actually runs.

Guard rails, in order: policy level -> dedupe -> quiet hours (unless urgent)
-> "is it still broken?" -> cooldown -> daily cap -> dry-run.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .config import Config
from .db import DB
from .deco import DecoController
from .rules import Finding

log = logging.getLogger(__name__)

VERIFY_AFTER_S = 30 * 60


def next_quiet_time(now: float, cfg: Config) -> float:
    """Epoch seconds of the next moment inside the quiet window (now, if we're in it)."""
    tz = ZoneInfo(cfg.hub.timezone)
    local = datetime.fromtimestamp(now, tz)
    qs, qe = cfg.policy.quiet_start, cfg.policy.quiet_end
    t = local.time()
    in_window = (qs <= t < qe) if qs < qe else (t >= qs or t < qe)
    if in_window:
        return now
    start = local.replace(hour=qs.hour, minute=qs.minute, second=0, microsecond=0)
    if start <= local:
        start += timedelta(days=1)
    return start.timestamp()


class Executor:
    def __init__(self, db: DB, cfg: Config, deco: DecoController | None):
        self.db, self.cfg, self.deco = db, cfg, deco

    # 1) a rule proposes a fix
    def consider(self, finding: Finding, now: float) -> None:
        a = finding.action
        if a is None or self.cfg.policy.level_num < a.min_level:
            return
        if self._blocked(a, finding.key, now):
            return
        pending = self.db.actions("status='pending' AND kind=? AND target=?", (a.kind, a.target))
        if pending:
            if a.urgent and not pending[0]["urgent"]:
                self.db.x("UPDATE actions SET urgent=1, scheduled_at=? WHERE id=?", (now, pending[0]["id"]))
            return
        when = now if a.urgent else next_quiet_time(now, self.cfg)
        self.db.x("INSERT INTO actions(created_at,kind,target,reason,finding_key,urgent,scheduled_at,status) "
                  "VALUES(?,?,?,?,?,?,?, 'pending')",
                  (now, a.kind, a.target, a.reason, finding.key, int(a.urgent), when))

    def _cooldown_h(self, kind: str) -> float:
        return self.cfg.policy.mesh_cooldown_hours if kind == "reboot_mesh" else self.cfg.policy.node_cooldown_hours

    def _blocked(self, a, finding_key: str, now: float) -> bool:
        """Don't even queue a fix that would just be refused (or was refused) again."""
        if self.db.actions("status IN ('done','dry-run') AND executed_at>=? AND (target=? OR kind='reboot_mesh')",
                           (now - self._cooldown_h(a.kind) * 3600, a.target), limit=1):
            return True
        if self.db.actions("status='skipped' AND kind=? AND target=? AND executed_at>=?",
                           (a.kind, a.target, now - self._cooldown_h(a.kind) * 3600), limit=1):
            return True
        if a.repeat_after_h and self.db.actions(
                "status IN ('done','dry-run') AND finding_key=? AND executed_at>=?",
                (finding_key, now - a.repeat_after_h * 3600), limit=1):
            return True
        return False

    # 2) the clock says it's time
    def run_due(self, now: float, open_keys: set[str]) -> None:
        for act in self.db.actions("status='pending' AND scheduled_at<=?", (now,), limit=20):
            self._run_one(act, now, open_keys)
        self._verify(now)

    def _finish(self, act_id: int, status: str, result: str, now: float, score_before=None) -> None:
        self.db.x("UPDATE actions SET status=?, result=?, executed_at=?, score_before=? WHERE id=?",
                  (status, result, now, score_before, act_id))

    def _run_one(self, act: dict, now: float, open_keys: set[str]) -> None:
        if act["finding_key"] not in open_keys:
            self._finish(act["id"], "cancelled", "The problem went away by itself.", now)
            return
        cooldown_h = self._cooldown_h(act["kind"])
        recent = self.db.actions(
            "status IN ('done','dry-run') AND executed_at>=? AND (target=? OR kind='reboot_mesh')",
            (now - cooldown_h * 3600, act["target"]), limit=1)
        if recent:
            self._finish(act["id"], "skipped",
                         f"Already restarted within the last {cooldown_h:g} h; not hammering it.", now)
            return
        today = self.db.actions("status IN ('done','dry-run') AND executed_at>=?", (now - 86400,), limit=100)
        if len(today) >= self.cfg.policy.max_actions_per_day:
            self._finish(act["id"], "skipped",
                         f"Daily limit of {self.cfg.policy.max_actions_per_day} fixes reached.", now)
            return

        before = self.db.mean_score_between(now - VERIFY_AFTER_S, now)
        names = {n["mac"]: n["name"] for n in self.db.known_nodes()}
        label = "the whole mesh" if act["kind"] == "reboot_mesh" else \
            f"Deco \u201c{names.get(act['target']) or act['target']}\u201d"
        if self.cfg.policy.dry_run:
            self._finish(act["id"], "dry-run", f"Would have restarted {label} (dry-run mode).", now, before)
            return
        if self.deco is None:
            self._finish(act["id"], "failed", "No Deco connection configured.", now, before)
            return
        try:
            if act["kind"] == "reboot_mesh":
                self.deco.reboot_mesh()
            else:
                self.deco.reboot_node(act["target"])
            log.warning("Restarted %s (%s)", label, act["reason"])
            self._finish(act["id"], "done", f"Restarted {label}.", now, before)
        except Exception as e:  # noqa: BLE001 - report any failure on the dashboard
            log.exception("Fix failed")
            self._finish(act["id"], "failed", f"Could not restart {label}: {e}", now, before)

    # 3) did it help?
    def _verify(self, now: float) -> None:
        for act in self.db.actions("status='done' AND score_after IS NULL AND executed_at<=?",
                                   (now - VERIFY_AFTER_S - 5 * 60,), limit=20):
            # skip the first 5 minutes while the Decos come back up
            after = self.db.mean_score_between(act["executed_at"] + 5 * 60,
                                               act["executed_at"] + 5 * 60 + VERIFY_AFTER_S)
            self.db.x("UPDATE actions SET score_after=? WHERE id=?", (after if after is not None else -1, act["id"]))

    def last_mesh_reboot(self) -> float | None:
        rows = self.db.actions("status='done' AND kind='reboot_mesh'", limit=1)
        return rows[0]["executed_at"] if rows else None
