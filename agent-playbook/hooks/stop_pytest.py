"""Stop hook: a red test suite keeps the turn open.

Registered in .claude/settings.json (a Stop hook in agent frontmatter would
become SubagentStop). Runs `pytest -q -x` in the project; on failure exits 2
with the tail of the output on stderr, so Claude sees why and keeps working.

No loop: when `stop_hook_active` is true (Claude is already continuing
because of a Stop hook) it exits 0 at once. So one red run blocks the stop
once; the next stop goes through even if the suite is still red, and the
failure stays visible in the transcript.

Environment:
    STOP_PYTEST=0            disable (e.g. docs-only sessions)
    STOP_PYTEST_TIMEOUT=300  seconds before giving up (non-blocking)
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from _hooklib import project_dir, read_payload, team_project

TAIL_LINES = 40


def has_tests(root: Path) -> bool:
    """True if the project looks like it has a pytest suite."""
    pyproject = root / "pyproject.toml"
    return (root / "tests").is_dir() or (
        pyproject.is_file() and "[tool.pytest" in pyproject.read_text(encoding="utf-8", errors="replace")
    )


def project_python(root: Path) -> str:
    """Prefer the project's virtualenv; fall back to the interpreter running this hook."""
    for candidate in (root / ".venv" / "bin" / "python", root / ".venv" / "Scripts" / "python.exe"):
        if candidate.is_file():
            return str(candidate)
    return sys.executable


def main() -> int:
    payload = read_payload()
    if payload.get("stop_hook_active"):
        return 0
    if os.environ.get("STOP_PYTEST") == "0":
        return 0
    root = project_dir(payload)
    if not team_project(root) or not has_tests(root):
        return 0

    timeout = int(os.environ.get("STOP_PYTEST_TIMEOUT", "300"))
    try:
        result = subprocess.run(
            [project_python(root), "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider"],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        print(f"stop_pytest: pytest did not finish in {timeout}s; not blocking.", file=sys.stderr)
        return 1  # non-blocking: shown to the user, the turn ends

    if result.returncode in (0, 5):  # 5 = no tests collected
        return 0
    tail = "\n".join((result.stdout + result.stderr).strip().splitlines()[-TAIL_LINES:])
    print(
        "[stop:pytest] The test suite is red (`pytest -q -x`). Fix it before finishing, or explain "
        f"why it can't be fixed now.\n--- last {TAIL_LINES} lines ---\n{tail}",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
