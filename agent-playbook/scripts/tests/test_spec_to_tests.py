"""Offline tests for scripts/spec_to_tests.py (no Claude call)."""

from __future__ import annotations

import shutil
import subprocess
import sys
from collections.abc import Callable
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


QUESTIONS = "\n## Agent Questions (QA)\n1. Constructor?\n\n## Answers to the QA questions\n1. OptionSpec(spot, strike)\n"


def test_answers_to_the_questions_reach_the_writer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Seen with real agents: the answers were dropped, so the same questions came back for ever."""
    monkeypatch.chdir(tmp_path)
    prompts: list[str] = []
    monkeypatch.setattr(s2t, "ask_claude", lambda prompt, *_: prompts.append(prompt) or s2t.Outcome(None, "- x", 0.0, ""))
    (tmp_path / "spec.md").write_text(THREAD + QUESTIONS + "\n## PM Answers\n- **Q:** a **A:** b\n", encoding="utf-8")
    s2t.main(["--issue", "7", "--spec", "spec.md"])
    assert "OptionSpec(spot, strike)" in prompts[0] and "1. Constructor?" in prompts[0] and "**A:** b" in prompts[0]
    assert "verdict" not in prompts[0] and "files..." not in prompts[0]


def test_answers_to_an_older_spec_are_left_out() -> None:
    assert s2t.clarifications(QUESTIONS + "\n## Groomed Specification\nnew\n") == ""


def test_the_writer_counts_in_the_budget(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "CLAUDE.md").write_text("execute_budget_usd: 0.60\n", encoding="utf-8")
    (tmp_path / "spec.md").write_text(THREAD, encoding="utf-8")
    calls: list[str] = []
    monkeypatch.setattr(s2t, "ask_claude", lambda *_: calls.append("x") or s2t.Outcome(None, "- gap", 0.20, ""))
    s2t.Budget(tmp_path).start()
    assert s2t.main(["--issue", "7", "--spec", "spec.md"]) == 3
    assert s2t.Budget(tmp_path).read() == (0.60, pytest.approx(0.20), 0)
    assert s2t.main(["--issue", "7", "--spec", "spec.md"]) == 1  # 0.50 does not fit in 0.40
    assert calls == ["x"]


def test_a_call_without_a_login_is_an_error_not_an_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    out = '{"type":"result","is_error":true,"result":"Not logged in · Please run /login"}'
    monkeypatch.setattr(s2t.subprocess, "run", lambda *_a, **_k: s2t.subprocess.CompletedProcess([], 1, out, ""))
    with pytest.raises(RuntimeError, match="inside the sandbox"):
        s2t.ask_claude("p", "sonnet", 0.5, 2)


# ── dev_team spec_to_tests.py: one command, no pipe ──────────────────────────
@pytest.fixture
def shell(tmp_path: Path) -> Callable[[str], subprocess.CompletedProcess[str]]:
    """Run a line with the real env.sh, a fake tracker and a script that shows what it received."""
    team = tmp_path / "my team" / ".claude"
    (team / "scripts").mkdir(parents=True)
    (team / "lib" / "tracker").mkdir(parents=True)
    shutil.copy(Path(__file__).resolve().parents[2] / "templates" / "env.sh.template", team / "env.sh")
    (team / "project.env").write_text("", encoding="utf-8")
    (team / "lib" / "tracker" / "tracker.sh").write_text(
        'tracker_view_issue_comments() { [[ "$2" == 7 ]] || return 1; echo "thread of $2"; }\n', encoding="utf-8")
    (team / "scripts" / "spec_to_tests.py").write_text(
        "import sys\nprint(sys.argv[1:], sys.stdin.read().strip())\nsys.exit(3)\n", encoding="utf-8")

    def run(line: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([shutil.which("bash") or "bash", "-c", f"source .claude/env.sh\n{line}"], cwd=team.parent,
                              capture_output=True, encoding="utf-8", stdin=subprocess.DEVNULL, check=False)

    return run


@pytest.mark.parametrize("line", ["dev_team spec_to_tests.py --issue 7 --acceptance", "dev_team spec_to_tests.py --acceptance --issue=7",
                                  "echo old form | dev_team spec_to_tests.py --issue 7 --acceptance"])
def test_dev_team_reads_the_issue_itself(shell: Callable[[str], subprocess.CompletedProcess[str]], line: str) -> None:
    done = shell(line)
    assert done.returncode == 3 and "thread of 7" in done.stdout and "--acceptance" in done.stdout


def test_an_unreadable_issue_runs_nothing(shell: Callable[[str], subprocess.CompletedProcess[str]]) -> None:
    done = shell("dev_team spec_to_tests.py --issue 8")
    assert (done.returncode, done.stdout) == (1, "") and "cannot read issue 8" in done.stderr


def test_a_spec_file_is_left_alone(shell: Callable[[str], subprocess.CompletedProcess[str]]) -> None:
    assert "thread" not in shell("dev_team spec_to_tests.py --issue 7 --spec s.md").stdout
