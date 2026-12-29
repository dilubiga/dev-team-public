"""Keep one /execute within a number of agents and an amount of money.

Used by run_headless.py for every role of the team, so no prompt can forget it:

    one agent per checkout   a second role started in the same folder waits. Two agents
                             never write the same files
    max_parallel             how many roles run at once (default: 1)
    execute_budget_usd       what one /execute may spend (default: 40)

Both numbers are lines of CLAUDE.md. The budget starts with ``batch.py start``,
which a human approves. A run reserves its own ceiling before it starts: if that
does not fit in what is left, nothing runs. When it ends, its real cost replaces
the reservation. A run whose cost is unknown (timeout, crash) keeps it.

    dev_team batch.py start      open a new budget
    dev_team batch.py status     what is spent, reserved and left

Without a ``start``, only the first two limits apply. Files: .claude/batch/,
never committed. The locks end with the process that holds them, even killed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import IO, Any

FOLDER = Path(".claude") / "batch"
DEFAULTS = {"max_parallel": "1", "execute_budget_usd": "40"}
POLL_S = 0.5


class Held(RuntimeError):
    """The run may not start now. Nothing was spent."""


@dataclass(frozen=True)
class Limits:
    """The two numbers of CLAUDE.md."""

    max_parallel: int
    budget_usd: float


def limits(root: Path) -> Limits:
    """Read them.

    Raises:
        Held: If one is not a positive number: a typo must not mean "no limit".
    """
    file = root / "CLAUDE.md"
    text = file.read_text(encoding="utf-8") if file.is_file() else ""
    values = {}
    for key, default in DEFAULTS.items():
        found = re.search(rf"^{key}:[ \t]*([^\s#]+)", text, re.MULTILINE)
        values[key] = found.group(1) if found else default
    try:
        result = Limits(int(values["max_parallel"]), float(values["execute_budget_usd"]))
    except ValueError as exc:
        raise Held(f"max_parallel or execute_budget_usd in CLAUDE.md is not a number: {exc}") from exc
    if result.max_parallel < 1 or not 0 < result.budget_usd < float("inf"):
        raise Held("max_parallel and execute_budget_usd in CLAUDE.md must be positive")
    return result


def folder(root: Path) -> Path:
    path = root / FOLDER
    path.mkdir(parents=True, exist_ok=True)
    ignore = path / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")
    return path


def try_lock(path: Path) -> IO[bytes] | None:
    """The open, locked file, or None if another process has it. Closing it frees it."""
    handle = path.open("ab")
    try:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


@contextmanager
def lock_any(paths: Sequence[Path], wait_s: float, what: str) -> Iterator[None]:
    """Hold one of these locks.

    Raises:
        Held: If none is free after `wait_s` seconds.
    """
    deadline = time.monotonic() + wait_s
    while True:
        for path in paths:
            handle = try_lock(path)
            if handle:
                with handle:
                    yield
                return
        if time.monotonic() >= deadline:
            raise Held(f"{what} after {wait_s:.0f}s")
        time.sleep(POLL_S)


def checkout_lock(root: Path, workdir: Path) -> Path:
    """The lock of one folder where agents work."""
    return folder(root) / f"checkout-{hashlib.sha256(str(workdir.resolve()).encode()).hexdigest()[:12]}.lock"


@contextmanager
def turn(root: Path, workdir: Path, wait_s: float) -> Iterator[None]:
    """Wait for the checkout, then for one of the ``max_parallel`` places."""
    places = [folder(root) / f"place-{n}.lock" for n in range(1, limits(root).max_parallel + 1)]
    with (lock_any([checkout_lock(root, workdir)], wait_s, f"another agent still works in {workdir}"),
          lock_any(places, wait_s, f"{len(places)} agent(s) still at work, the maximum (max_parallel)")):
        yield


def ceilings(root: Path) -> dict[str, float]:
    """What one run of each role may cost in this project.

    Raises:
        Held: If role_budget_usd cannot be read.
    """
    from run_headless import ROLE_LIMITS, role_budgets  # run_headless.py imports this module

    try:
        own = role_budgets(root)
    except ValueError as exc:
        raise Held(str(exc)) from exc
    return {role: own.get(role, limit.max_budget_usd) for role, limit in ROLE_LIMITS.items()}


class Budget:
    """What the current /execute has spent. Every method takes the ledger's lock."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.file = folder(root) / "ledger.jsonl"

    @contextmanager
    def locked(self) -> Iterator[None]:
        with lock_any([self.file.with_suffix(".lock")], 30, "the budget file is locked"):
            yield

    def read(self) -> tuple[float | None, float, float]:
        """(budget or None if never started, spent, reserved by runs that have not reported a cost)."""
        budget: float | None = None
        spent, open_runs = 0.0, {}
        for line in self.file.read_text(encoding="utf-8").splitlines() if self.file.is_file() else []:
            try:
                event = json.loads(line)
                usd = float(event["usd"])
                if event["event"] == "start":
                    budget, spent, open_runs = usd, 0.0, {}
                elif event["event"] == "reserve":
                    open_runs[event["id"]] = usd
                elif open_runs.pop(event["id"], None) is not None:  # else: a run of the previous budget
                    spent += usd
            except (ValueError, KeyError, TypeError) as exc:
                raise Held(f"{FOLDER.as_posix()}/{self.file.name} is damaged: a human starts a new budget "
                           "after moving it away") from exc
        return budget, spent, sum(open_runs.values())

    def add(self, event: str, usd: float, **more: Any) -> None:
        line = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),  # noqa: UP017 (Python 3.10)
                "event": event, "usd": round(usd, 6), **more}
        with self.file.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(line, ensure_ascii=False) + "\n")

    def start(self) -> float:
        amount = limits(self.root).budget_usd
        with self.locked():
            self.add("start", amount)
        return amount

    def reserve(self, usd: float, label: str, role: str) -> str:
        """Set a run's ceiling aside; returns its id, or "" when no budget was started.

        Raises:
            Held: If it does not fit in what is left.
        """
        with self.locked():
            budget, spent, reserved = self.read()
            if budget is None:
                return ""
            left = budget - spent - reserved
            if usd > left + 1e-9:
                raise Held(f"budget: the {role} may cost {usd:.2f} $, {max(left, 0):.2f} $ left of {budget:.2f} $ "
                           f"({spent:.2f} $ spent, {reserved:.2f} $ reserved)")
            run_id = uuid.uuid4().hex
            self.add("reserve", usd, id=run_id, label=label, role=role)
            return run_id

    def settle(self, run_id: str, usd: float) -> None:
        with self.locked():
            self.add("settle", usd, id=run_id)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("start", "status"))
    args = parser.parse_args(argv)
    root = Path.cwd()
    try:
        budget = Budget(root)
        if args.command == "start":
            amount = budget.start()
            print(f"budget: {amount:.2f} $, {limits(root).max_parallel} agent(s) at once")
            for role, usd in ceilings(root).items():
                if usd > amount:
                    print(f"WARNING: the {role} will never start: its ceiling is {usd:.2f} $. A human lowers it with "
                          "role_budget_usd, or raises execute_budget_usd, in CLAUDE.md")
            return 0
        total, spent, reserved = budget.read()
    except Held as exc:
        print(f"batch: {exc}", file=sys.stderr)
        return 1
    print(f"spent {spent:.2f} $, reserved {reserved:.2f} $, "
          + ("no budget started" if total is None else f"left {max(total - spent - reserved, 0):.2f} $ of {total:.2f} $"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
