"""Tests for scripts/worktree_handoff.py on real temporary git repositories."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from worktree_handoff import HandoffError, collect, patch_path

GIT_ID = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *GIT_ID, *args], check=True, capture_output=True,
                          text=True).stdout


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    main = tmp_path / "main"
    main.mkdir()
    git(main, "init", "-q")
    (main / "src.py").write_text("x = 1\n")
    git(main, "add", "-A")
    git(main, "commit", "-qm", "init")
    return main


def add_worktree(main: Path, name: str) -> Path:
    wt = main.parent / name
    git(main, "worktree", "add", "-q", str(wt), "-b", name)
    return wt


def test_collect_moves_changes_and_removes_worktree(repo: Path) -> None:
    wt = add_worktree(repo, "swe1")
    (wt / "src.py").write_text("x = 2\n")
    (wt / "new.py").write_text("y = 3\n")

    result = collect(repo, wt, issue=7)

    assert (repo / "src.py").read_text() == "x = 2\n"
    assert (repo / "new.py").read_text() == "y = 3\n"
    assert set(result.files) == {"src.py", "new.py"}
    assert result.worktree_removed and not wt.exists()
    assert "swe1" not in git(repo, "branch")
    assert patch_path(repo, 7).exists()
    assert (repo / ".claude" / "handoff" / ".gitignore").read_text() == "*\n"
    assert git(repo, "log", "--oneline").count("\n") == 1  # nothing committed


def test_rework_replaces_previous_attempt_without_duplicating(repo: Path) -> None:
    wt = add_worktree(repo, "swe1")
    (wt / "src.py").write_text("x = 2\n")
    collect(repo, wt, issue=7)

    wt2 = add_worktree(repo, "swe2")  # starts from HEAD: does not contain attempt 1
    git(wt2, "apply", str(patch_path(repo, 7)))  # what the rework SWE does first
    (wt2 / "src.py").write_text("x = 2\nz = 4\n")
    collect(repo, wt2, issue=7)

    assert (repo / "src.py").read_text() == "x = 2\nz = 4\n"


def test_main_checkout_as_worktree_is_a_no_op(repo: Path) -> None:
    (repo / "src.py").write_text("x = 9\n")
    result = collect(repo, repo, issue=1)
    assert result.skipped_reason and (repo / "src.py").read_text() == "x = 9\n"


def test_base_mismatch_is_refused(repo: Path) -> None:
    wt = add_worktree(repo, "swe1")
    (repo / "other.py").write_text("o = 1\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "moved on")
    with pytest.raises(HandoffError) as err:
        collect(repo, wt, issue=3)
    assert err.value.code == 3 and "baseRef" in str(err.value)


def test_no_changes_leaves_no_patch(repo: Path) -> None:
    wt = add_worktree(repo, "swe1")
    result = collect(repo, wt, issue=5)
    assert result.patch is None and not patch_path(repo, 5).exists()
