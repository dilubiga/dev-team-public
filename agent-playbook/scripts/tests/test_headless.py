"""run_headless.py and model_report.py, without calling Claude."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

import model_report
from run_headless import RunConfig, classify, parse_output, run

CFG = RunConfig("haiku", 5, 0.1, "default")
OK = {"type": "result", "subtype": "success", "is_error": False, "result": "done", "num_turns": 2, "session_id": "s",
      "total_cost_usd": 0.01, "permission_denials": [], "modelUsage": {"claude-haiku-9": {}}}


def test_command_always_has_the_limits() -> None:
    cmd = " ".join(CFG.command())
    for flag in ("--max-turns 5", "--max-budget-usd 0.1", "--permission-mode default", "--output-format json",
                 "--strict-mcp-config"):
        assert flag in cmd


@pytest.mark.parametrize("bad", [{"max_turns": 0}, {"max_budget_usd": 0}, {"permission_mode": "bypassPermissions"}])
def test_unlimited_or_unsafe_runs_are_refused(bad: dict) -> None:
    with pytest.raises(ValueError, match="must be"):
        RunConfig(**{"model": "haiku", "max_turns": 5, "max_budget_usd": 0.1, "permission_mode": "default", **bad})


@pytest.mark.parametrize(
    ("change", "code", "status"),
    [({}, 0, "ok"),
     ({"is_error": True}, 1, "error"),
     ({"subtype": "error_max_turns"}, 0, "error"),
     ({}, 1, "error"),
     ({"permission_denials": [{"tool_name": "Bash", "tool_input": {"command": "rm x"}}]}, 0, "blocked"),
     ({"result": "**EXECUTE BLOCKED: no tracker"}, 0, "blocked"),
     ({"result": "The gate is not blocked. BLOCKED is a word."}, 0, "ok"),
     ({"modelUsage": {"claude-opus-9": {}}}, 0, "wrong_model")],
)
def test_status(change: dict, code: int, status: str) -> None:
    assert classify({**OK, **change}, code, "", CFG)[0] == status


def test_warning_lines_before_the_json_are_ignored() -> None:
    assert parse_output("Ignoring 68 entries: not trusted\n" + json.dumps(OK))["result"] == "done"
    assert parse_output("no json") is None


@pytest.mark.skipif(os.name == "nt", reason="fake claude is a shell script")
def test_run_logs_one_line_and_hides_the_prompt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = tmp_path / "bin" / "claude"
    fake.parent.mkdir()
    fake.write_text(f"#!/bin/sh\ncat >/dev/null\nprintf '%s\\n' '{json.dumps(OK)}'\n", encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}:{os.environ['PATH']}")
    log = tmp_path / "logs" / "headless.jsonl"
    record, answer = run("my secret prompt", CFG, tmp_path, log)
    (line,) = log.read_text(encoding="utf-8").splitlines()
    assert (record.status, record.exit_code, answer) == ("ok", 0, "done")
    assert json.loads(line)["cost_usd"] == 0.01 and "secret" not in line
    assert (log.parent / ".gitignore").read_text(encoding="utf-8") == "*\n"


def test_report_counts_turns_per_model_and_role() -> None:
    base = {"model": "m1", "role": "main", "mismatch": False}
    text, bad = model_report.render([{**base, "event": "Stop"}, {**base, "event": "Stop"},
                                     {**base, "event": "PostToolUse"},
                                     {"model": "m2", "role": "tester", "event": "SubagentStop", "mismatch": True}])
    assert "| m1 | 2 | 67% |" in text and "| tester | m2 | 1 | 0 | 1 |" in text and bad == 1


def test_report_cli_needs_a_log(tmp_path: Path) -> None:
    proc = subprocess.run([sys.executable, str(SCRIPTS / "model_report.py")], cwd=tmp_path, check=False)
    assert proc.returncode == 2


def test_report_says_when_no_model_was_recorded(tmp_path: Path) -> None:
    file = tmp_path / "log.jsonl"
    file.write_text('{"ts": "2026-12-24", "event": "Stop", "role": "main", "model": null}\n', encoding="utf-8")
    proc = subprocess.run([sys.executable, str(SCRIPTS / "model_report.py"), "--log", str(file)], cwd=tmp_path,
                          capture_output=True, encoding="utf-8", check=False)
    assert proc.returncode == 2
    assert "2.1.345" in proc.stderr
