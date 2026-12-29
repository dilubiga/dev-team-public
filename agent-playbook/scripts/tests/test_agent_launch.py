"""Roles are launched by name, with limits. `claude --agent <path>` fails with "not found"."""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

import pytest

PLAYBOOK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PLAYBOOK / "scripts"))

import run_headless
from run_headless import ROLE_LIMITS, RunConfig, RunRecord, agent_model

ROLES = sorted(p.stem for p in (PLAYBOOK / "agents").glob("*.md"))
PATH_FORM = re.compile(r"--agent[ =]+[\"']?[^\s\"'`]*(?:/|\.md\b)")
TEXT = {".md", ".sh", ".py", ".template", ".json"}


def test_no_file_launches_an_agent_by_path() -> None:
    found = [f"{p.relative_to(PLAYBOOK)}:{n}" for p in sorted(PLAYBOOK.rglob("*"))
             if p.is_file() and p.suffix in TEXT and p != Path(__file__).resolve()
             for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if PATH_FORM.search(line)]
    assert not found


@pytest.mark.parametrize(("line", "bad"), [
    ("claude --agent .claude/agents/tester.md", True), ("claude --agent tester.md", True),
    ('claude --agent "./tester"', True), ("claude --agent tester", False),
    ("run_headless.py --agent dev-team:tester \"Read a/b.md\"", False)])
def test_the_scan_itself(line: str, bad: bool) -> None:
    assert bool(PATH_FORM.search(line)) is bad


def test_execute_goes_through_the_wrapper_with_known_roles() -> None:
    text = (PLAYBOOK / "skills" / "execute" / "SKILL.md").read_text(encoding="utf-8")
    assert not re.search(r"^claude ", text, re.MULTILINE)
    launched = re.findall(r"^dev_team run_headless\.py --agent (\S+)", text, re.MULTILINE)
    assert set(launched) == {"product-manager", "software-engineer", "qa-reviewer", "tester", "technical-writer"}


def test_every_role_has_limits_and_a_model(tmp_path: Path) -> None:
    assert sorted(ROLE_LIMITS) == ROLES
    shutil.copytree(PLAYBOOK / "agents", tmp_path / ".claude" / "agents")
    assert all(agent_model(r, tmp_path) in {"haiku", "sonnet", "opus"} for r in ROLES)
    assert agent_model("dev-team:tester", tmp_path) == agent_model("tester", tmp_path)
    assert agent_model("unknown", tmp_path) == ""


@pytest.fixture
def configs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[RunConfig]:
    """Calls main() in a project where tester is on sonnet; collects what would be run."""
    agents = tmp_path / ".claude" / "agents"
    agents.mkdir(parents=True)
    (agents / "tester.md").write_text("---\nname: tester\nmodel: sonnet\n---\nmodel: opus\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(run_headless, "IS_PLUGIN", False)  # as copied in a project; test_plugin.py has the plugin
    seen: list[RunConfig] = []

    def fake_run(_prompt: str, cfg: RunConfig, _cwd: Path, _log: Path) -> tuple[RunRecord, str]:
        seen.append(cfg)
        return RunRecord("", "", cfg.agent, cfg.model, (), "ok", 0, (), 0.0, 1, 0.0, "", ""), "done"

    monkeypatch.setattr(run_headless, "run", fake_run)
    return seen


@pytest.mark.parametrize("name", ["tester", "dev-team:tester"])
def test_a_role_brings_its_limits_and_model(name: str, configs: list[RunConfig]) -> None:
    assert run_headless.main(["--agent", name, "Test issue #7"]) == 0
    (cfg,) = configs
    want = ROLE_LIMITS["tester"]
    assert (cfg.agent, cfg.model, cfg.max_turns, cfg.max_budget_usd, cfg.permission_mode) == (
        name, "sonnet", want.max_turns, want.max_budget_usd, want.permission_mode)


def test_an_option_wins_over_the_role(configs: list[RunConfig]) -> None:
    run_headless.main(["--agent", "tester", "--model", "haiku", "--max-turns", "3", "--max-budget-usd", "0.1", "x"])
    assert (configs[0].model, configs[0].max_turns, configs[0].max_budget_usd) == ("haiku", 3, 0.1)


@pytest.mark.parametrize("argv", [
    ["x"], ["--agent", "my-agent", "--model", "haiku", "x"], ["--agent", ".claude/agents/tester.md", "x"],
    ["--agent", "tester.md", "x"], ["--agent", "tester", "--max-turns", "0", "x"],
    ["--agent", "software-engineer", "x"]])  # last one: no agent file here, so no model
def test_a_run_without_limits_or_with_a_path_never_starts(argv: list[str], configs: list[RunConfig]) -> None:
    with pytest.raises(SystemExit) as stop:
        run_headless.main(argv)
    assert stop.value.code == 2 and not configs
