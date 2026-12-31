"""Helpers shared by the tasks' ``check.py``, ``setup.py`` and ``change.py`` scripts.

A check prints exactly one JSON line on stdout: ``{"success": bool, "detail": str}``.
Hidden tests live next to the task and are never copied into the clone, so the
agents cannot read or edit them.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def pytest(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run pytest inside the clone, with the clone importable."""
    env = dict(os.environ, PYTHONPATH=str(repo), PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *args],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def suite_passes(repo: Path) -> tuple[bool, str]:
    """The clone's own test suite is green."""
    proc = pytest(repo)
    return proc.returncode == 0, proc.stdout.strip().splitlines()[
        -1
    ] if proc.stdout else proc.stderr[-300:]


def hidden_tests_pass(repo: Path, hidden: Path, *args: str) -> tuple[bool, str]:
    """Run a hidden test file against the clone without leaving it there."""
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / hidden.name
        shutil.copy(hidden, target)
        proc = pytest(repo, str(target), "--rootdir", str(repo), *args)
    tail = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else proc.stderr[-300:]
    return proc.returncode == 0, tail


def mutant_killed(repo: Path, file: str, old: str, new: str, *test_args: str) -> tuple[bool, str]:
    """Apply a one-line mutation, run tests, restore. True if a test fails."""
    path = repo / file
    original = path.read_text(encoding="utf-8")
    if original.count(old) != 1:
        return False, f"mutation site not found exactly once in {file}"
    path.write_text(original.replace(old, new), encoding="utf-8")
    try:
        proc = pytest(repo, *test_args)
    finally:
        path.write_text(original, encoding="utf-8")
    return proc.returncode != 0, "killed" if proc.returncode != 0 else "survived"


def remove_function(path: Path, name: str) -> None:
    """Delete a top-level ``def name(...)`` block from a Python file."""
    text = path.read_text(encoding="utf-8")
    pattern = re.compile(
        rf"^def {re.escape(name)}\(.*?(?=^def |^# -{{5,}}|^class |\Z)", re.DOTALL | re.MULTILINE
    )
    new, count = pattern.subn("", text, count=1)
    if count != 1:
        raise SystemExit(f"function {name} not found in {path}")
    path.write_text(new, encoding="utf-8")


def replace_once(path: Path, old: str, new: str) -> None:
    """Replace a snippet that must occur exactly once."""
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise SystemExit(f"expected exactly one occurrence in {path}: {old!r}")
    path.write_text(text.replace(old, new), encoding="utf-8")


def git_restore(repo: Path, rev: str, *paths: str) -> None:
    """Bring files back from a given revision of the clone."""
    subprocess.run(
        ["git", "checkout", rev, "--", *paths], cwd=repo, check=True, capture_output=True
    )


def emit(success: bool, detail: str) -> None:
    print(json.dumps({"success": bool(success), "detail": detail}))


_TEST_DEF = re.compile(
    r"^(?:    )?def (test_\w+)\(.*?(?=^(?:    )?def |^class |^# -{5,}|\Z)", re.DOTALL | re.MULTILINE
)


def base_commit(repo: Path) -> str:
    """The commit the eval runner made before any agent ran."""
    out = subprocess.run(
        ["git", "rev-list", "-n1", "--grep=^eval base", "HEAD"],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    ).stdout.strip()
    if not out:
        raise SystemExit("eval base commit not found")
    return out


def test_functions(text: str) -> dict[str, str]:
    """Map test function name → its source text."""
    return {m.group(1): m.group(0) for m in _TEST_DEF.finditer(text)}


def new_tests(repo: Path) -> dict[str, tuple[str, str]]:
    """Tests added since the eval base: name → (relative file, source)."""
    base = base_commit(repo)
    found: dict[str, tuple[str, str]] = {}
    for path in sorted((repo / "tests").rglob("test_*.py")):
        rel = path.relative_to(repo).as_posix()
        old = subprocess.run(
            ["git", "show", f"{base}:{rel}"],
            cwd=repo,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        ).stdout
        before = set(test_functions(old))
        for name, src in test_functions(path.read_text(encoding="utf-8")).items():
            if name not in before:
                found[name] = (rel, src)
    return found
