"""model_sentinel.py, fed with the real Stop / SubagentStop / PostToolUse payloads."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HOOKS))

from model_sentinel import matches


def set_up(project: Path) -> None:
    """These hooks run from the plugin folder, where they only act in a project that was set up."""
    (project / ".claude").mkdir(parents=True, exist_ok=True)
    (project / ".claude" / "project.env").touch()


def run(project: Path, event: str, expected: str | None = None, **changes: object) -> subprocess.CompletedProcess[str]:
    data = json.loads((HOOKS / "tests" / "payloads" / f"{event}.json").read_text(encoding="utf-8")) | changes
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_EXPECTED_MODEL"} | {"CLAUDE_PROJECT_DIR": str(project)}
    set_up(project)
    if expected:
        env["CLAUDE_EXPECTED_MODEL"] = expected
    return subprocess.run([sys.executable, str(HOOKS / "model_sentinel.py")], input=json.dumps(data), env=env,
                          capture_output=True, text=True, check=False)


def log(project: Path) -> list[dict]:
    text = (project / ".claude" / "model-log.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


@pytest.mark.parametrize(
    ("expected", "actual", "ok"),
    [("opus", "claude-opus-9-1", True), ("opus", "claude-sonnet-9-1", False), ("claude-opus-9-1", "claude-opus-9-1", True),
     ("claude-opus-9-1", "claude-opus-9-1-20991231", True), ("claude-opus-9-1[1m]", "claude-opus-9-1", True),
     ("claude-opus-9-1", "claude-opus-8", False), ("claude-opus-9", "claude-opus-9-1", False)],
)
def test_matching(expected: str, actual: str, ok: bool) -> None:
    assert matches(expected, actual) is ok


def test_logs_model_and_context_window_without_expectation(tmp_path: Path) -> None:
    assert run(tmp_path, "Stop").returncode == 0
    (record,) = log(tmp_path)
    assert record["model"].startswith("claude-") and record["context_window_size"] > 0
    assert (record["role"], record["mismatch"]) == ("main", False)


def test_stop_mismatch_exits_2_once(tmp_path: Path) -> None:
    first = run(tmp_path, "Stop", "sonnet")
    assert first.returncode == 2 and "expected `sonnet`" in first.stderr
    assert run(tmp_path, "Stop", "sonnet", stop_hook_active=True).returncode == 0  # no loop
    assert [r["mismatch"] for r in log(tmp_path)] == [True, True]


def test_post_tool_use_warns_once_per_model(tmp_path: Path) -> None:
    assert [run(tmp_path, "PostToolUse", "sonnet").returncode for _ in range(3)] == [2, 0, 0]
    assert run(tmp_path, "PostToolUse", "sonnet", model="claude-haiku-9").returncode == 2
    assert len(log(tmp_path)) == 4


def test_subagent_is_compared_with_its_own_role(tmp_path: Path) -> None:
    agents = tmp_path / ".claude" / "agents"
    agents.mkdir(parents=True)
    (agents / "qa-reviewer.md").write_text("---\nname: qa-reviewer\nmodel: haiku\n---\n", encoding="utf-8")
    ok = run(tmp_path, "SubagentStop", "opus", agent_type="qa-reviewer", model="claude-haiku-9")
    bad = run(tmp_path, "SubagentStop", "opus", agent_type="qa-reviewer", model="claude-opus-9")
    other = run(tmp_path, "SubagentStop", "sonnet", agent_type="Explore")
    assert (ok.returncode, bad.returncode, other.returncode) == (0, 2, 0)


def test_missing_model_never_blocks_but_is_said_once(tmp_path: Path) -> None:
    first = run(tmp_path, "Stop", "opus", model=None)
    second = run(tmp_path, "PostToolUse", "opus", model=None, session_id=log(tmp_path)[0]["session_id"])
    assert (first.returncode, second.returncode) == (0, 0)
    assert "2.1.345" in json.loads(first.stdout)["systemMessage"]
    assert second.stdout == ""
    assert [(r["model"], r["mismatch"]) for r in log(tmp_path)] == [(None, False)] * 2
