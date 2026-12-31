"""Tests for checklib, plus an optional validation of every task's check.

The validation needs the private task folder and a local clone of the target
project: set ``EVAL_TASKS`` and ``EVAL_SOURCE`` (skipped otherwise). For each task with a
check it asserts that the check fails on the starting state and passes on the
reference solution (``oracle.py``), so a check can neither pass for free nor
reject a correct fix.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

EVALS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(EVALS))

import checklib as c

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]


@pytest.fixture()
def tiny_repo(tmp_path):
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "tests").mkdir()
    (repo / "src" / "__init__.py").write_text("")
    (repo / "src" / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    (repo / "tests" / "test_calc.py").write_text(
        "from src.calc import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n\n\n"
        "def test_other():\n    assert True\n"
    )
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run([*GIT, "commit", "-qm", "eval base: tiny"], cwd=repo, check=True)
    return repo


def test_suite_passes_and_fails(tiny_repo):
    ok, tail = c.suite_passes(tiny_repo)
    assert ok and "passed" in tail
    (tiny_repo / "src" / "calc.py").write_text("def add(a, b):\n    return a - b\n")
    assert c.suite_passes(tiny_repo)[0] is False


def test_hidden_tests_run_outside_the_clone(tiny_repo, tmp_path):
    hidden = tmp_path / "hidden_test.py"
    hidden.write_text(
        "from src.calc import add\n\n\ndef test_hidden():\n    assert add(2, 2) == 4\n"
    )
    ok, tail = c.hidden_tests_pass(tiny_repo, hidden)
    assert ok and "1 passed" in tail
    assert not list(tiny_repo.rglob("hidden_test.py"))


def test_mutant_killed_and_restored(tiny_repo):
    killed, why = c.mutant_killed(tiny_repo, "src/calc.py", "a + b", "a - b", "tests")
    assert killed and why == "killed"
    assert "a + b" in (tiny_repo / "src" / "calc.py").read_text()
    survived, why = c.mutant_killed(tiny_repo, "src/calc.py", "a + b", "b + a", "tests")
    assert not survived and why == "survived"
    missing, why = c.mutant_killed(tiny_repo, "src/calc.py", "nope", "x")
    assert not missing and "not found" in why


def test_remove_function_and_replace_once(tiny_repo):
    path = tiny_repo / "tests" / "test_calc.py"
    c.remove_function(path, "test_other")
    assert "test_other" not in path.read_text() and "test_add" in path.read_text()
    with pytest.raises(SystemExit):
        c.remove_function(path, "test_missing")
    c.replace_once(path, "1, 2", "2, 1")
    with pytest.raises(SystemExit):
        c.replace_once(path, "add", "x")


def test_new_tests_and_base_commit(tiny_repo):
    path = tiny_repo / "tests" / "test_calc.py"
    path.write_text(path.read_text() + "\n\ndef test_new():\n    # Hull 10th ed.\n    assert 1\n")
    added = c.new_tests(tiny_repo)
    assert list(added) == ["test_new"]
    assert added["test_new"][0] == "tests/test_calc.py" and "Hull" in added["test_new"][1]


def test_base_commit_missing(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run([*GIT, "commit", "-q", "--allow-empty", "-m", "other"], cwd=tmp_path, check=True)
    with pytest.raises(SystemExit):
        c.base_commit(tmp_path)


def test_git_restore(tiny_repo):
    (tiny_repo / "src" / "calc.py").write_text("broken\n")
    c.git_restore(tiny_repo, "HEAD", "src/calc.py")
    assert "a + b" in (tiny_repo / "src" / "calc.py").read_text()


def test_emit(capsys):
    c.emit(True, "fine")
    assert json.loads(capsys.readouterr().out) == {"success": True, "detail": "fine"}


# ── optional: validate every task check against the target project ─────────

SOURCE = os.environ.get("EVAL_SOURCE")
TASKS = Path(os.environ["EVAL_TASKS"]) if os.environ.get("EVAL_TASKS") else None
CHECKED = sorted(p.parent for p in TASKS.glob("*/check.py")) if TASKS else []
ENV = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, [str(EVALS), os.environ.get("PYTHONPATH", "")]))}


def _prepare(task_dir: Path, tmp_path: Path, with_solution: bool) -> Path:
    repo = tmp_path / "repo"
    subprocess.run(["git", "clone", "-q", SOURCE, str(repo)], check=True)
    # The task's own start: the project has moved on since, and an oracle written
    # for that code can break newer tests.
    base = json.loads((task_dir / "task.json").read_text(encoding="utf-8"))["base"]
    subprocess.run(["git", "checkout", "-q", base], cwd=repo, check=True)
    if (task_dir / "setup.py").exists():
        subprocess.run([sys.executable, str(task_dir / "setup.py"), str(repo)], check=True, env=ENV)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(
        [*GIT, "commit", "-q", "--allow-empty", "-m", "eval base: v"], cwd=repo, check=True
    )
    if with_solution:
        subprocess.run([sys.executable, str(task_dir / "oracle.py"), str(repo)], check=True, env=ENV)
    return repo


@pytest.mark.skipif(not (SOURCE and TASKS), reason="set EVAL_SOURCE and EVAL_TASKS")
@pytest.mark.parametrize("task_dir", CHECKED, ids=[p.name for p in CHECKED])
@pytest.mark.parametrize("with_solution", [False, True], ids=["start-fails", "oracle-passes"])
def test_task_check_is_discriminating(task_dir, with_solution, tmp_path):
    repo = _prepare(task_dir, tmp_path, with_solution)
    proc = subprocess.run(
        [sys.executable, str(task_dir / "check.py"), str(repo)],
        capture_output=True,
        text=True,
        check=False,
        env=ENV,
    )
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    assert result["success"] is with_solution, result["detail"]
