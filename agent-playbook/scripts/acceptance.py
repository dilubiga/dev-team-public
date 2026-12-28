"""Acceptance tests written from the spec before the code, and approved by a human.

    tests/acceptance/issue_7.py        while the task is in progress: pytest does not
                                       collect this name, so the other tasks stay green
    tests/acceptance/test_issue_7.py   once the task is done: part of the suite

Approved = committed. No role that writes code or tests may commit, and
handoff_gate.py refuses a run that changed an acceptance test.

    run_py .claude/scripts/acceptance.py check --issue 7
        0 approved, 3 not written yet, 4 waiting for a human (new, or changed since the approval)
    run_py .claude/scripts/acceptance.py finish --issue 7
        before the final commit: gives the file its test_ name

Run them by path: run_pytest tests/acceptance/issue_7.py
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

FOLDER = "tests/acceptance"


def names(issue: int) -> tuple[str, str]:
    """Path while in progress, path once done."""
    return f"{FOLDER}/issue_{issue}.py", f"{FOLDER}/test_issue_{issue}.py"


def committed(root: Path, name: str) -> bytes | None:
    """Content in the last commit, or None."""
    proc = subprocess.run(["git", "show", f"HEAD:./{name}"], cwd=root, capture_output=True, check=False)
    return proc.stdout if proc.returncode == 0 else None


def state(root: Path, issue: int) -> tuple[int, str]:
    """(exit code, message) for `check`."""
    present = [n for n in names(issue) if (root / n).is_file()]
    if not present:
        return 3, f"no acceptance tests for issue {issue}"
    if len(present) == 2:
        return 4, f"both {present[0]} and {present[1]} exist: a human keeps the right one"
    content = (root / present[0]).read_bytes().replace(b"\r\n", b"\n")
    if any((old := committed(root, n)) is not None and old.replace(b"\r\n", b"\n") == content for n in names(issue)):
        return 0, f"approved: {present[0]}"
    return 4, f"waiting for a human: {present[0]}"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("check", "finish"))
    parser.add_argument("--issue", type=int, required=True)
    args = parser.parse_args(argv)
    root = Path.cwd()
    code, message = state(root, args.issue)
    if args.command == "finish" and code == 3:
        code = 0  # a human went without
    elif args.command == "finish" and code == 0:
        pending, done = names(args.issue)
        if (root / pending).is_file():
            (root / pending).rename(root / done)
        message = f"part of the suite: {done}"
    print(message)
    return code


if __name__ == "__main__":
    sys.exit(main())
