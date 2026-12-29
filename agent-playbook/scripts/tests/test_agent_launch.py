"""Roles are launched by name, with limits. `claude --agent <path>` fails with "not found"."""

from __future__ import annotations

import io
import re
import shutil
import sys
from pathlib import Path

import pytest

PLAYBOOK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PLAYBOOK / "scripts"))

import batch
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
    launched = re.findall(r"^\s*(?:\| )?dev_team run_headless\.py --agent (\S+)", text, re.MULTILINE)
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

    def fake_run(_prompt: str, cfg: RunConfig, *_: object) -> tuple[RunRecord, str]:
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


def test_a_project_sets_its_own_ceilings(configs: list[RunConfig]) -> None:
    Path("CLAUDE.md").write_text("role_budget_usd: tester=1.5, software-engineer=3  # small tickets\n", encoding="utf-8")
    run_headless.main(["--agent", "dev-team:tester", "x"])
    run_headless.main(["--agent", "tester", "--max-budget-usd", "0.1", "x"])
    assert [c.max_budget_usd for c in configs] == [1.5, 0.1]


@pytest.mark.parametrize("value", ["testr=1", "tester", "tester=0", "tester=-1", "tester=1,5", "tester=nan"])
def test_a_ceiling_that_cannot_be_read_stops_the_launch(value: str, configs: list[RunConfig]) -> None:
    Path("CLAUDE.md").write_text(f"role_budget_usd: {value}\n", encoding="utf-8")
    with pytest.raises(SystemExit) as stop:
        run_headless.main(["--agent", "tester", "x"])
    assert stop.value.code == 2 and not configs


def test_batch_start_names_a_role_that_could_never_start(configs: list[RunConfig], capsys: pytest.CaptureFixture[str]) -> None:
    guide = Path("CLAUDE.md")
    guide.write_text("execute_budget_usd: 5\n", encoding="utf-8")
    batch.main(["start"])
    assert "WARNING: the software-engineer will never start" in capsys.readouterr().out
    guide.write_text("execute_budget_usd: 5\nrole_budget_usd: " + ", ".join(f"{r}=1" for r in ROLES) + "\n", encoding="utf-8")
    batch.main(["start"])
    assert "WARNING" not in capsys.readouterr().out


def test_piped_text_is_added_to_the_prompt(monkeypatch: pytest.MonkeyPatch, configs: list[RunConfig]) -> None:
    prompts: list[str] = []
    real = run_headless.run
    monkeypatch.setattr(run_headless, "run", lambda prompt, *a: (prompts.append(prompt), real(prompt, *a))[1])
    monkeypatch.setattr(sys, "stdin", io.StringIO("the spec"))
    run_headless.main(["--agent", "tester", "--with-stdin", "Review:"])
    run_headless.main(["--agent", "tester", "Test"])
    assert prompts == ["Review:\n\nthe spec", "Test"]


def test_execute_launches_roles_with_plain_commands() -> None:
    """With $(...) or a heredoc, the command stays in the sandbox and the launcher cannot write its files."""
    text = (PLAYBOOK / "skills" / "execute" / "SKILL.md").read_text(encoding="utf-8")
    blocks = [b for b in re.findall(r"```bash\n(.*?)```", text, re.DOTALL) if "run_headless.py --agent" in b]
    assert blocks and not [b for b in blocks if "$(" in b or "<<" in b]
