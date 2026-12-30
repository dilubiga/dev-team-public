"""PostToolUse / PostToolUseFailure (Bash) hook: record every pytest run of an unattended agent.

run_headless.py sets DEV_TEAM_EVIDENCE to a journal of its own for each run and
reads it at the end (scripts/handoff_gate.py): an agent that says "SWE COMPLETE"
or "QA PASS" must have the test run to show for it. Without that variable (your
own session) this hook does nothing.

Both events are needed: a Bash command that exits non-zero fires
PostToolUseFailure only, so a red run would otherwise leave no trace.

One JSON line per pytest command: counts, exit status, whether it covered the
whole suite, where it ran, and a fingerprint of the code as it was then. If the
hook cannot tell, it says so in ``problem`` and the handoff is refused.

A report posted on the issue gets a line too (``comment``, ``title``): an agent whose first
attempt was refused has done its work if the same report went through afterwards.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from _hooklib import (
    UnparseableCommand,
    full_stdout,
    program,
    project_dir,
    read_payload,
    simple_commands,
    split_redirects,
    strip_heredocs,
)
from trim_output import runs_pytest

JOURNAL_VAR = "DEV_TEAM_EVIDENCE"
ANSI = re.compile(r"\x1b\[[0-9;]*m")
SUMMARY = re.compile(r"^=*\s*((?:\d+ [a-z ]+(?:, )?)+|no tests ran) in [\d.]+s\b.*$", re.MULTILINE)
COUNT = re.compile(r"(\d+) (subtests )?(passed|failed|error)")
# Not a test run: nothing to record.
INFO_FLAGS = frozenset({"--co", "--collect-only", "--version", "-V", "-h", "--help", "--fixtures", "--markers"})
# Options that leave part of the suite out, and options whose value is the next word.
PARTIAL = ("-k", "-m", "--lf", "--last-failed", "--sw", "--stepwise", "--deselect", "--ignore", "--ignore-glob")
VALUED = frozenset({"-p", "-n", "-c", "-o", "-W", "-r", "--tb", "--maxfail", "--durations", "--rootdir", "--cov",
                    "--cov-report", "--junitxml", "--basetemp", "--color", "--timeout"})
WHOLE_SUITE = frozenset({".", "./", "tests", "tests/", "./tests", "./tests/"})
ACCEPTANCE = re.compile(r"^(?:\./)?(tests/acceptance/issue_\d+\.py)$")
# Not code: changing these after the tests does not make the result stale.
NOT_CODE = ("_docs/", "tracker/", "logs/", ".claude/")


TITLE = re.compile(r"^#+ .*$", re.MULTILINE)
QUOTED_HEREDOC = re.compile(r"\$\(cat <<-?\s*'\w+'")


def report(command: str) -> tuple[str, str] | None:
    """(issue number, title) of a command that posts one report on an issue and does nothing else, or None."""
    rest = QUOTED_HEREDOC.sub("", strip_heredocs(command))  # its body is plain text
    try:
        calls = list(simple_commands(command))
    except UnparseableCommand:
        return None
    if "$(" in rest or "`" in rest or len(calls) != 1 or calls[0][0] != "tracker_comment_issue" or "--id" not in calls[0][:-1]:
        return None
    title = TITLE.search(command)
    return (calls[0][calls[0].index("--id") + 1].lstrip("#"),
            re.sub(r"\(.*?\)", "", title.group(0)).strip() if title else "")  # "(part 1 of 2)" may change


def git(root: Path, *args: str) -> str:
    """stdout of a git command run in `root`; raises CalledProcessError on failure."""
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, encoding="utf-8",
                          errors="surrogateescape", check=True).stdout


def head(root: Path) -> str:
    """The current commit, or "" in a repository without any."""
    proc = subprocess.run(["git", "-C", str(root), "rev-parse", "--verify", "-q", "HEAD"], capture_output=True,
                          encoding="utf-8", check=False)
    return proc.stdout.strip()


def digest(path: Path) -> str:
    """Content hash; "" for a file that no longer exists."""
    if path.is_symlink():
        return "link:" + os.readlink(path)
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def snapshot(root: Path) -> dict[str, str]:
    """Files under `root` that differ from the last commit (new ones included, ignored ones not) → content."""
    tracked = git(root, "diff", "--name-only", "-z", "--relative", "HEAD") if head(root) else git(root, "ls-files", "-z")
    new = git(root, "ls-files", "-z", "--others", "--exclude-standard")
    names = {n for n in (tracked + new).split("\0") if n and not n.endswith(("/", ".pyc"))}
    return {n: digest(root / n) for n in sorted(names)}


def is_code(name: str) -> bool:
    return not name.endswith(".md") and not name.startswith(NOT_CODE)


def fingerprint(root: Path) -> str:
    """One hash for the state of the code under `root`."""
    state = [head(root), sorted((n, d) for n, d in snapshot(root).items() if is_code(n))]
    return hashlib.sha256(json.dumps(state).encode()).hexdigest()


def pytest_args(command: str) -> list[list[str]]:
    """Arguments of each pytest call in `command`."""
    calls = []
    for words in simple_commands(command):
        words = split_redirects(words)[0]
        if program(words[0]) in ("pytest", "py.test", "run_pytest"):
            calls.append(words[1:])
        elif "pytest" in words[1:4]:
            calls.append(words[words.index("pytest") + 1:])
    return calls


def paths(args: list[str]) -> list[str] | None:
    """The files and folders given to pytest; None if an option leaves tests out."""
    found, skip = [], False
    for arg in args:
        if skip:
            skip = False
        elif arg.startswith("-"):
            if arg.split("=")[0] in PARTIAL or (arg[:2] in ("-k", "-m") and not arg.startswith("--")):
                return None
            skip = arg in VALUED
        else:
            found.append(arg)
    return found


def covers_everything(args: list[str]) -> bool:
    """True if nothing in the arguments narrows the suite. Acceptance tests may be named next to its folder."""
    named = paths(args)
    if named is None:
        return False
    rest = [p for p in named if not ACCEPTANCE.match(p)]
    return all(p in WHOLE_SUITE for p in rest) and (bool(rest) or not named)


def acceptance_files(args: list[str]) -> list[str]:
    """Acceptance tests of tasks in progress (see scripts/acceptance.py) that this pytest call runs whole.

    None when a folder that holds them is given too: pytest 9 then leaves them out, as their name is not test_*.py.
    """
    named = paths(args) or []
    found = [m.group(1) for p in named if (m := ACCEPTANCE.match(p))]
    return found if len(found) == len(named) else []


def counts(output: str) -> dict[str, Any] | None:
    """Last summary's `passed`; failures and errors of every summary. None = no summary seen.

    `each`: `passed` of every summary, for a command that runs pytest several times.
    """
    found = SUMMARY.findall(ANSI.sub("", output))
    if not found:
        return None
    every = [(int(n), sub, name) for line in found for n, sub, name in COUNT.findall(line)]
    each = [sum(int(n) for n, sub, name in COUNT.findall(line) if name == "passed" and not sub) for line in found]
    return {"passed": each[-1], "each": each,
            "failed": sum(n for n, _, name in every if name == "failed"),
            "errors": sum(n for n, _, name in every if name == "error")}


def run_root(payload: dict[str, Any]) -> Path:
    """Where the tests ran: the agent's worktree, or the project."""
    project = project_dir(payload)
    top = Path(git(Path(payload.get("cwd") or project), "rev-parse", "--show-toplevel").strip()).resolve()
    main = Path(git(project, "rev-parse", "--show-toplevel").strip()).resolve()
    return project if top == main else top


def record(payload: dict[str, Any], command: str) -> dict[str, Any] | None:
    """The journal line for this command, or None if it did not run tests."""
    try:
        calls = pytest_args(command)
    except UnparseableCommand:
        calls = []
    if calls and all(INFO_FLAGS & set(args) for args in calls):
        return None
    response = payload.get("tool_response")
    if payload.get("hook_event_name") == "PostToolUseFailure":
        output, ok = str(payload.get("error") or ""), False
    elif isinstance(response, dict):
        stdout = full_stdout(response)  # None: the last summary may be missing, so none counts
        output = "" if stdout is None else f"{stdout}\n{response.get('stderr') or ''}"
        ok = not response.get("interrupted")
    else:
        output, ok = "", False
    result = counts(output)
    root = run_root(payload)
    return {"command": command[:300], "exit_ok": ok, "seen": result is not None,
            **(result or {"passed": 0, "each": [], "failed": 0, "errors": 0}),
            "full": any(covers_everything(args) for args in calls),
            "acceptance": [f for args in calls for f in acceptance_files(args)], "root": str(root), "code": fingerprint(root)}


def main() -> int:
    payload = read_payload()
    journal = os.environ.get(JOURNAL_VAR)
    command = (payload.get("tool_input") or {}).get("command") or ""
    if not journal or payload.get("tool_name") != "Bash":
        return 0
    try:
        if runs_pytest(command):
            line = record(payload, command)
        elif payload.get("hook_event_name") == "PostToolUse" and (posted := report(command)):
            line = {"comment": posted[0], "title": posted[1]}
        else:
            return 0
    except Exception as exc:  # noqa: BLE001 - a missing line could hide a red run: record the failure instead
        line = {"command": command[:300], "problem": f"{type(exc).__name__}: {exc}"[:300]}
    if line is not None:
        with Path(journal).open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(line) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
