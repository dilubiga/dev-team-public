#!/usr/bin/env python3
"""Score an existing results file again with the current rules.

Usage:
    python evals/rescore.py --tasks-dir DIR results/in.jsonl results/out.jsonl

QA-only records get their success and false-alarm fields recomputed from what
the record kept (verdict and the end of each stage's answer). The old values
stay in ``score_v1``, so a comparison can always go back to them. Pipeline
records are copied unchanged. No model runs: this costs nothing.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from run_eval import Task, load_tasks, score

SCORED = ("success", "bug_found", "bug_missed", "false_alarm", "justified_flag")


def rescore_record(record: dict, tasks: dict[str, Task]) -> dict:
    """Return a copy of one record scored with the current rules."""
    if record.get("kind") != "qa" or "qa_verdicts" not in record or record.get("task") not in tasks:
        return record
    task = tasks[record["task"]]
    out = dict(record)
    out.setdefault("score_v1", {k: record.get(k) for k in SCORED if k in record})
    out.update(score(task, record, {"success": None}, ""))
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tasks-dir", type=Path, required=True)
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args(argv)
    lines = [line for line in args.source.read_text(encoding="utf-8").splitlines() if line.strip()]
    tasks = {t.id: t for t in load_tasks(args.tasks_dir)}
    changed = 0
    with args.target.open("w", encoding="utf-8") as fh:
        for line in lines:
            record = json.loads(line)
            new = rescore_record(record, tasks)
            changed += any(new.get(k) != record.get(k) for k in SCORED)
            fh.write(json.dumps(new) + "\n")
    print(f"{len(lines)} record(s), {changed} with a new score -> {args.target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
