"""Stop a task that goes round in circles. The other tasks carry on.

run_headless.py records the outcome of every role run that has a ``--label``
(``/execute`` uses ``issue-N``). It refuses to launch anything more for that
task, before spending a cent, after:

    3 returns               QA FAIL or PM REJECTED, since the last PM ACCEPTED
    2 failed runs in a row  of the same role: error, limit reached, refused tool
                            call, wrong model, handoff without evidence (but not a
                            folder that nobody trusted: that is not the task's fault)

An agent that stops to ask a question ("... BLOCKED") did not fail, nor one that
finished its work although a tool call was refused: a human looks at the call, and
its result counts. A run that never started does not count either.

Only a human starts a stopped task again, once the cause is known:

    python .claude/scripts/breaker.py status
    python .claude/scripts/breaker.py reset --label issue-7

One file per task in .claude/breaker/, never committed. A reset is added to the
file, so the history stays. A damaged file counts as stopped.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path

FOLDER = Path(".claude") / "breaker"
MAX_RETURNS = 3
MAX_FAILURES = 2
RETURNED = re.compile(r"^\W*(?:QA (?:CYCLE \d+ )?FAIL\b|REJECTED:)", re.MULTILINE)
ACCEPTED = re.compile(r"^\W*ACCEPTED:", re.MULTILINE)


class Breaker:
    """The history of one task."""

    def __init__(self, root: Path, label: str) -> None:
        label = re.sub(r"^issue-0+(?=\d)", "issue-", label)  # the file tracker writes #001: same task as issue-1
        name = re.sub(r"[^A-Za-z0-9_-]", "_", label)[:60]
        if name != label:  # two labels must never share a file
            name += "-" + hashlib.sha256(label.encode()).hexdigest()[:8]
        self.label = label
        self.file = root / FOLDER / f"{name}.jsonl"

    def events(self) -> list[dict[str, str]]:
        """What happened since the last reset.

        Raises:
            ValueError: If a line cannot be read.
        """
        events: list[dict[str, str]] = []
        damaged = False
        for line in self.file.read_text(encoding="utf-8").splitlines() if self.file.is_file() else []:
            try:
                event = json.loads(line)
                if event["result"] == "reset":
                    events, damaged = [], False
                else:
                    events.append({"role": str(event["role"]), "result": str(event["result"])})
            except (ValueError, KeyError, TypeError):
                damaged = True
        if damaged:
            raise ValueError(f"{self.file.name} is damaged")
        return events

    def why_open(self) -> str:
        """Why the task is stopped, or ""."""
        try:
            events = self.events()
        except (OSError, ValueError) as exc:
            return f"its history cannot be read ({exc})"
        returns = 0
        failures: dict[str, int] = {}
        for event in events:
            role, result = event["role"], event["result"]
            failures[role] = failures.get(role, 0) + 1 if result == "failed" else 0
            returns = 0 if result == "accepted" else returns + (result == "returned")
        if returns >= MAX_RETURNS:
            return f"sent back {returns} times by QA or the PM"
        stuck = [role for role, count in failures.items() if count >= MAX_FAILURES]
        return f"{failures[stuck[0]]} failed runs in a row of the {stuck[0]}" if stuck else ""

    def add(self, role: str, result: str, detail: str = "") -> None:
        """Append one event."""
        self.file.parent.mkdir(parents=True, exist_ok=True)
        (self.file.parent / ".gitignore").write_text("*\n", encoding="utf-8")
        line = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),  # noqa: UP017 (Python 3.10)
                "label": self.label, "role": role, "result": result, "detail": detail[:300]}
        with self.file.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(line, ensure_ascii=False) + "\n")

    def record_run(self, role: str, status: str, reasons: Sequence[str], answer: str, *, finished: bool = False) -> None:
        """Count a run that took place. ``finished``: only tool calls were refused, and the role gave its result."""
        if status == "blocked" and all(r.startswith("the answer says") for r in reasons):
            return  # a question for a human
        if status != "ok" and not finished:
            self.add(role, "failed", f"{status}: {'; '.join(reasons)}")
        elif RETURNED.search(answer):
            self.add(role, "returned")
        else:
            self.add(role, "accepted" if ACCEPTED.search(answer) else "ok")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="list the stopped tasks")
    sub.add_parser("reset", help="let a task run again (humans only)").add_argument("--label", required=True)
    args = parser.parse_args(argv)
    if args.command == "reset":
        breaker = Breaker(Path.cwd(), args.label)
        if not breaker.file.is_file():
            parser.error(f"no history for {args.label} in {FOLDER}")
        breaker.add("human", "reset")
        print(f"{args.label}: can run again")
        return 0
    stopped = 0
    for file in sorted((Path.cwd() / FOLDER).glob("*.jsonl")):
        breaker = Breaker(Path.cwd(), file.stem)
        breaker.file = file
        for line in file.read_text(encoding="utf-8", errors="replace").splitlines():
            found = re.search(r'"label": ("(?:[^"\\]|\\.)*")', line)
            if found:
                breaker.label = json.loads(found.group(1))
                break
        reason = breaker.why_open()
        if reason:
            stopped += 1
            print(f"{breaker.label}: stopped, {reason}")
    print(f"{stopped} task(s) stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
