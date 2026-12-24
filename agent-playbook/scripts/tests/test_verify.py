"""verify.py: the verdict, its reasons, and the oracle manifest."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "verify.py"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]


def run(root: Path, *args: str, claude: bool = False) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
    if claude:
        env["CLAUDECODE"] = "1"
    return subprocess.run([sys.executable, str(SCRIPT), "--root", str(root), *args],
                          capture_output=True, text=True, env=env, check=False)


def commit(root: Path) -> None:
    subprocess.run([*GIT, "add", "-A"], cwd=root, check=True)
    subprocess.run([*GIT, "commit", "-qm", "x"], cwd=root, check=True)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "tests" / "golden").mkdir(parents=True)
    (tmp_path / "tests" / "golden" / "ref.json").write_text('{"price": 4.759}\n', encoding="utf-8")
    (tmp_path / "tests" / "test_ok.py").write_text("def test_ok() -> None:\n    assert True\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    assert run(tmp_path, "--write-manifest").returncode == 0
    commit(tmp_path)
    return tmp_path


def report(root: Path) -> tuple[int, dict]:
    proc = run(root)
    return proc.returncode, json.loads(proc.stdout)


def test_clean_project_is_ok_and_reports_the_skip(project: Path) -> None:
    code, data = report(project)
    assert (code, data["verdict"], data["reasons"]) == (0, "OK", [])
    assert data["skipped"] == ["mypy: no mypy configuration in this project"]


def test_broken_test_is_ko_and_named(project: Path) -> None:
    (project / "tests" / "test_bad.py").write_text("def test_bad() -> None:\n    assert sum([1, 2]) == 4\n", encoding="utf-8")
    code, data = report(project)
    assert (code, data["verdict"]) == (1, "KO")
    assert len(data["reasons"]) == 1 and "tests/test_bad.py::test_bad" in data["reasons"][0]


def test_lint_error_is_ko(project: Path) -> None:
    (project / "mod.py").write_text("import os\n", encoding="utf-8")
    code, data = report(project)
    assert code == 1 and data["reasons"][0].startswith("ruff:")


def test_changed_golden_is_ko_even_when_committed(project: Path) -> None:
    (project / "tests" / "golden" / "ref.json").write_text('{"price": 9.999}\n', encoding="utf-8")
    assert "uncommitted change: tests/golden/ref.json" in report(project)[1]["reasons"][0]
    commit(project)
    assert "modified: tests/golden/ref.json" in report(project)[1]["reasons"][0]


def test_golden_and_manifest_changed_together_is_ko(project: Path) -> None:
    (project / "tests" / "golden" / "ref.json").write_text('{"price": 9.999}\n', encoding="utf-8")
    run(project, "--write-manifest")
    code, data = report(project)
    assert code == 1 and "uncommitted change" in data["reasons"][0]


def test_added_or_deleted_golden_is_ko(project: Path) -> None:
    golden = project / "tests" / "golden"
    (golden / "new.json").write_text("{}\n", encoding="utf-8")
    assert "not in the manifest: tests/golden/new.json" in report(project)[1]["reasons"][0]
    (golden / "new.json").unlink()
    (golden / "ref.json").unlink()
    assert "missing: tests/golden/ref.json" in report(project)[1]["reasons"][0]


def test_crlf_checkout_still_matches(project: Path) -> None:
    (project / "tests" / "golden" / "ref.json").write_bytes(b'{"price": 4.759}\r\n')
    commit(project)
    assert report(project)[0] == 0


def test_missing_manifest_is_ko(project: Path) -> None:
    (project / "tests" / "golden" / "MANIFEST.sha256").unlink()
    commit(project)
    assert "no tests/golden/MANIFEST.sha256" in report(project)[1]["reasons"][0]


def test_agents_cannot_accept_an_oracle_change(project: Path) -> None:
    before = (project / "tests" / "golden" / "MANIFEST.sha256").read_bytes()
    (project / "tests" / "golden" / "ref.json").write_text("{}\n", encoding="utf-8")
    proc = run(project, "--write-manifest", claude=True)
    assert proc.returncode == 2 and "Refused" in proc.stderr
    assert (project / "tests" / "golden" / "MANIFEST.sha256").read_bytes() == before


def test_project_without_tests_or_oracles_is_ok_with_skips(tmp_path: Path) -> None:
    code, data = report(tmp_path)
    assert code == 0
    assert {s.split(":")[0] for s in data["skipped"]} == {"mypy", "pytest", "golden"}
