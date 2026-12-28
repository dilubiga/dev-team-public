"""Offline tests for scripts/spec_to_tests.py (no Claude call)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import spec_to_tests as s2t

THREAD = """# Task 007
raw description

## Groomed Specification

### Summary
old version

## Implementation Report
files...

## Groomed Specification

### Summary
Put-call parity helper.

### Acceptance Criteria
- [ ] `bs_demo.pricing.parity_gap(spec)` returns call - put - (S - K e^{-rT})

## QA Report
verdict
"""


def test_extract_takes_last_spec_and_stops_at_next_h2() -> None:
    spec = s2t.extract_section(THREAD, s2t.SPEC_HEADING)
    assert spec is not None
    assert "Put-call parity helper." in spec and "old version" not in spec
    assert "### Acceptance Criteria" in spec and "QA Report" not in spec


def test_extract_missing_heading() -> None:
    assert s2t.extract_section("no spec here", s2t.SPEC_HEADING) is None


def test_parse_answer_code_block() -> None:
    code, gaps = s2t.parse_answer("Here:\n```python\ndef test_a() -> None:\n    assert True\n```\n")
    assert gaps is None and code is not None and "def test_a" in code


def test_parse_answer_gaps() -> None:
    code, gaps = s2t.parse_answer("SPEC_GAPS:\n- module path not given")
    assert code is None and gaps == "- module path not given"


def test_validate_rejects_module_without_tests() -> None:
    with pytest.raises(ValueError):
        s2t.validate("def helper() -> int:\n    return 1\n")
    s2t.validate("def test_ok() -> None:\n    assert 1\n")


def test_refuses_to_overwrite(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    spec = tmp_path / "spec.md"
    spec.write_text(THREAD)
    out = tmp_path / "tests"
    out.mkdir()
    (out / "test_issue_7_spec.py").write_text("x")
    assert s2t.main(["--issue", "7", "--spec", str(spec), "--out", str(out)]) == 2


def test_writes_validated_module(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, str] = {}

    def fake(prompt: str, model: str, budget: float, max_turns: int) -> s2t.Outcome:
        captured["prompt"] = prompt
        return s2t.Outcome("def test_parity() -> None:\n    assert True\n", None, 0.01, "")

    monkeypatch.setattr(s2t, "ask_claude", fake)
    spec = tmp_path / "spec.md"
    spec.write_text(THREAD)
    assert s2t.main(["--issue", "7", "--spec", str(spec), "--out", str(tmp_path / "out")]) == 0
    written = (tmp_path / "out" / "test_issue_7_spec.py").read_text()
    assert written.startswith('"""Acceptance tests for issue #7') and "def test_parity" in written
    assert "Put-call parity helper." in captured["prompt"] and "old version" not in captured["prompt"]


def test_gaps_exit_3_and_write_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(s2t, "ask_claude", lambda *a: s2t.Outcome(None, "- no module path", 0.0, ""))
    spec = tmp_path / "spec.md"
    spec.write_text(THREAD)
    assert s2t.main(["--issue", "7", "--spec", str(spec), "--out", str(tmp_path / "out")]) == 3
    assert not (tmp_path / "out").exists()


def test_acceptance_file_is_not_collected_yet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(s2t, "ask_claude", lambda *_: s2t.Outcome("def test_a() -> None:\n    assert True\n", None, 0.0, ""))
    (tmp_path / "spec.md").write_text("## Groomed Specification\nx\n", encoding="utf-8")
    assert s2t.main(["--issue", "7", "--spec", "spec.md", "--acceptance"]) == 0
    assert [p.name for p in (tmp_path / "tests" / "acceptance").iterdir()] == ["issue_7.py"]
