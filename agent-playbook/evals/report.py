#!/usr/bin/env python3
"""Summarise eval results, or compare two result files.

Usage:
    python evals/report.py evals/results/base.jsonl
    python evals/report.py evals/results/base.jsonl evals/results/after.jsonl

Each metric is reported as mean +/- sample standard deviation over the
repetitions, plus min..max, so a change is judged against the spread and
not only against the average.
"""

from __future__ import annotations

import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

METRICS = (
    "success",
    "work_ok",
    "marker_misses",
    "handoff_refusals",
    "cost_usd",
    "duration_s",
    "turns",
    "bug_found",
    "bug_missed",
    "false_alarm",
    "justified_flag",
)


def load(path: Path) -> list[dict[str, Any]]:
    """Read the usable records of a results file, one per (task, rep).

    Runs cut short by the plan's usage limit, or that crashed, say nothing
    about the team and are left out, as ``run_eval.py --resume`` does. When
    a pair appears twice, the later record wins.
    """
    from run_eval import usable  # same directory; imported late to keep report.py light

    kept: dict[tuple[str, int], dict[str, Any]] = {}
    skipped = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        if usable(record):
            kept[(record["task"], int(record.get("rep", 0)))] = record
        else:
            skipped += 1
    if skipped:
        print(f"{path.name}: {skipped} unusable record(s) left out", file=sys.stderr)
    return list(kept.values())


def as_number(value: Any) -> float | None:
    """Booleans count as 0/1; missing or non-applicable values are skipped."""
    if value is None:
        return None
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        return float(value)
    return None


def spread(values: list[float]) -> dict[str, float]:
    """Mean, standard deviation, min and max of a list (empty → zeros)."""
    if not values:
        return {"n": 0, "mean": 0.0, "sd": 0.0, "min": 0.0, "max": 0.0}
    sd = statistics.stdev(values) if len(values) > 1 else 0.0
    return {
        "n": len(values),
        "mean": statistics.fmean(values),
        "sd": sd,
        "min": min(values),
        "max": max(values),
    }


def summarise(records: list[dict[str, Any]]) -> dict[str, dict[str, dict[str, float]]]:
    """Per task, then ``__all__``: spread of every metric."""
    by_task: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        by_task[rec["task"]].append(rec)
        by_task["__all__"].append(rec)
    out: dict[str, dict[str, dict[str, float]]] = {}
    for task, recs in sorted(by_task.items()):
        out[task] = {}
        for metric in METRICS:
            values = [v for v in (as_number(r.get(metric)) for r in recs) if v is not None]
            out[task][metric] = spread(values)
    return out


def fmt(stat: dict[str, float], metric: str) -> str:
    if stat["n"] == 0:
        return "-"
    if metric in ("success", "work_ok"):
        return f"{stat['mean'] * 100:.0f}% (n={stat['n']})"
    return f"{stat['mean']:.2f} +/- {stat['sd']:.2f} [{stat['min']:.2f}..{stat['max']:.2f}]"


def table(summary: dict[str, dict[str, dict[str, float]]]) -> str:
    """Markdown table, one row per task."""
    head = "| task | " + " | ".join(METRICS) + " |"
    sep = "|---" * (len(METRICS) + 1) + "|"
    rows = [head, sep]
    for task, stats in summary.items():
        rows.append(f"| {task} | " + " | ".join(fmt(stats[m], m) for m in METRICS) + " |")
    return "\n".join(rows)


def compare(before: dict[str, Any], after: dict[str, Any]) -> str:
    """Overall before/after with the change and whether it exceeds the spread."""
    rows = ["| metric | before | after | delta | beyond spread? |", "|---|---|---|---|---|"]
    for metric in METRICS:
        b, a = before["__all__"][metric], after["__all__"][metric]
        if b["n"] == 0 or a["n"] == 0:
            continue
        delta = a["mean"] - b["mean"]
        noise = max(b["sd"], a["sd"])
        flag = "yes" if abs(delta) > noise else "no"
        rows.append(f"| {metric} | {fmt(b, metric)} | {fmt(a, metric)} | {delta:+.2f} | {flag} |")
    return "\n".join(rows)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) not in (1, 2):
        print(__doc__, file=sys.stderr)
        return 2
    first = summarise(load(Path(args[0])))
    print(table(first))
    if len(args) == 2:
        second = summarise(load(Path(args[1])))
        print()
        print(table(second))
        print()
        print(compare(first, second))
    return 0


if __name__ == "__main__":
    sys.exit(main())
