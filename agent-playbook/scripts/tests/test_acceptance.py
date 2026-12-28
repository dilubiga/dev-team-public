"""Acceptance tests: written before the code, approved by a commit, then part of the suite."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

PLAYBOOK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PLAYBOOK / "scripts"))

import acceptance


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "tests" / "acceptance").mkdir(parents=True)
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    commit(tmp_path)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def commit(root: Path) -> None:
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run([*git, "add", "-A"], cwd=root, check=True)
    subprocess.run([*git, "commit", "-qm", "x"], cwd=root, check=True)


def test_from_missing_to_done(root: Path) -> None:
    pending, done = (root / n for n in acceptance.names(7))
    check, finish = ["check", "--issue", "7"], ["finish", "--issue", "7"]
    assert acceptance.main(check) == 3
    assert acceptance.main(finish) == 0  # the human went without
    pending.write_text("def test_a(): assert False\n", encoding="utf-8")
    assert acceptance.main(check) == acceptance.main(finish) == 4  # nobody approved it
    assert pending.is_file()
    commit(root)
    assert acceptance.main(check) == 0 and acceptance.main(["check", "--issue", "8"]) == 3
    pending.write_text("def test_a(): pass\n", encoding="utf-8")
    assert acceptance.main(check) == 4  # changed since
    commit(root)
    assert acceptance.main(finish) == 0 and done.is_file() and not pending.exists()
    assert acceptance.main(check) == acceptance.main(finish) == 0
    pending.write_text("", encoding="utf-8")
    assert acceptance.main(check) == 4


def test_a_pending_file_does_not_redden_the_suite(root: Path) -> None:
    (root / "tests" / "test_ok.py").write_text("def test_ok(): pass\n", encoding="utf-8")
    (root / "tests" / "acceptance" / "issue_7.py").write_text("import not_written_yet\n", encoding="utf-8")
    run = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    assert subprocess.run(run, cwd=root, capture_output=True, check=False).returncode == 0
    alone = subprocess.run([*run, "tests/acceptance/issue_7.py"], cwd=root, capture_output=True, text=True, check=False)
    assert alone.returncode != 0 and "not_written_yet" in alone.stdout


def test_execute_asks_before_the_code() -> None:
    text = (PLAYBOOK / "skills" / "execute" / "SKILL.md").read_text(encoding="utf-8")
    assert text.index("acceptance.py check") < text.index('"Implement issue #{NUMBER}"')
    assert text.index("acceptance.py finish") < text.index("EXECUTE READY TO COMMIT")
    assert "Answer the blocked agent" in text
