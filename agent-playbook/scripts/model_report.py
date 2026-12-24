"""Turns per model and per role, from ``.claude/model-log.jsonl`` (written by model_sentinel.py).

    run_py .claude/scripts/model_report.py [--log FILE] [--since 2026-12-01]

One turn = one Stop or SubagentStop event. PostToolUse events are counted as
tool calls. Exit code 1 if any event ran on an unexpected model, 2 if the log is
missing or never names a model (Claude Code older than 2.1.345).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import Counter
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

LOG = logging.getLogger("model_report")
TURN_EVENTS = frozenset({"Stop", "SubagentStop"})


def read(path: Path, since: str = "") -> Iterator[dict[str, Any]]:
    """Valid records, oldest first; damaged lines are skipped and counted."""
    bad = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            bad += 1
            continue
        if isinstance(record, dict) and str(record.get("ts", "")) >= since:
            yield record
    if bad:
        LOG.warning("%d unreadable line(s) skipped", bad)


def render(records: Iterable[dict[str, Any]]) -> tuple[str, int]:
    """(markdown report, number of mismatching events)."""
    turns: Counter[tuple[str, str]] = Counter()
    tools: Counter[tuple[str, str]] = Counter()
    bad: Counter[tuple[str, str]] = Counter()
    for r in records:
        key = (str(r.get("role")), str(r.get("model")))
        (turns if r.get("event") in TURN_EVENTS else tools)[key] += 1
        bad[key] += bool(r.get("mismatch"))
    keys = sorted(turns.keys() | tools.keys())
    models: Counter[str] = Counter()
    for (_, model), count in turns.items():
        models[model] += count
    total = sum(models.values())
    lines = ["## Turns per model", "", "| Model | Turns | Share |", "|---|---|---|"]
    lines += [f"| {m} | {n} | {n / total:.0%} |" for m, n in models.most_common()]
    lines += ["", "## Turns per role", "", "| Role | Model | Turns | Tool calls | Unexpected model |",
              "|---|---|---|---|---|"]
    lines += [f"| {r} | {m} | {turns[r, m]} | {tools[r, m]} | {bad[r, m] or '-'} |" for r, m in keys]
    return "\n".join(lines), sum(bad.values())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--log", type=Path, default=Path(".claude") / "model-log.jsonl")
    parser.add_argument("--since", default="", help="ISO date or timestamp (UTC)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="model_report: %(message)s")
    if not args.log.is_file():
        LOG.error("%s not found: is model_sentinel.py declared in settings.json and the folder trusted?", args.log)
        return 2
    records = list(read(args.log, args.since))
    unnamed = sum(not r.get("model") for r in records)
    if unnamed:
        LOG.warning("%d of %d event(s) without a model: Claude Code 2.1.345 or later is needed", unnamed, len(records))
    report, mismatches = render(r for r in records if r.get("model"))
    sys.stdout.write(report + "\n")
    if records and unnamed == len(records):
        return 2
    return 1 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
