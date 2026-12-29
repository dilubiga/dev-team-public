"""The dev-team plugin: manifest, a project set up with it, its hooks, and the migration from copies."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PLAYBOOK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PLAYBOOK / "scripts"))

import migrate_to_plugin
import run_headless
from playbook_init import find_bash, run_init

TEMPLATE = json.loads((PLAYBOOK / "templates" / "settings.json.template").read_text(encoding="utf-8"))


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.autocrlf=false",
                           *args], cwd=cwd, capture_output=True, text=True, check=True).stdout


def commit(project: Path) -> None:
    git(project, "init", "-q")
    git(project, "add", "-A")
    git(project, "commit", "-qm", "init")


def files(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and ".git" not in p.relative_to(root).parts}


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "my project"
    run_init(root, "web-app", "--plugin")
    return root


def hook(name: str, project: Path, payload: dict, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(PLAYBOOK / "hooks" / name)], input=json.dumps({"cwd": str(project), **payload}),
                          capture_output=True, text=True, check=False,
                          env={**os.environ, "CLAUDE_PROJECT_DIR": str(project), **env})


# ── Manifest ─────────────────────────────────────────────────────────────────
def test_manifests_name_what_exists() -> None:
    manifest = load(PLAYBOOK / ".claude-plugin" / "plugin.json")
    (entry,) = load(PLAYBOOK.parent / ".claude-plugin" / "marketplace.json")["plugins"]
    assert entry["name"] == manifest["name"] == "dev-team" and (PLAYBOOK.parent / entry["source"]).resolve() == PLAYBOOK
    assert "version" not in entry and manifest["version"]  # one place to change
    (needs,) = manifest["dependencies"]
    assert "version" not in needs  # superpowers has no `superpowers--v…` tag: a range would break the install
    assert needs["marketplace"] in load(PLAYBOOK.parent / ".claude-plugin" / "marketplace.json")["allowCrossMarketplaceDependenciesOn"]
    assert {Path(a).stem for a in manifest["agents"]} == set(run_headless.ROLE_LIMITS)
    assert {p.parent.name for p in (PLAYBOOK / "skills").glob("*/SKILL.md")} == {"execute", "verify", "init"}


def test_the_plugin_declares_the_same_hooks_as_the_template() -> None:
    text = (PLAYBOOK / "hooks" / "hooks.json").read_text(encoding="utf-8")
    assert json.loads(text.replace("${CLAUDE_PLUGIN_ROOT}/hooks/", "$CLAUDE_PROJECT_DIR/.claude/hooks/"))["hooks"] == TEMPLATE["hooks"]


@pytest.mark.skipif(os.name == "nt", reason="needs symlinks; Windows has `python`")
def test_hooks_run_where_python_is_only_called_python3(project: Path, tmp_path: Path) -> None:
    """Ubuntu, Debian and macOS have no `python`: a guard that cannot start would refuse every command."""
    config = json.loads((PLAYBOOK / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    guards = [h["command"] for group in config["PreToolUse"] for h in group["hooks"]]
    payload = {"cwd": str(project), "tool_name": "Bash", "tool_input": {"command": "ls"}}

    def run(command: str, path: Path) -> int:
        return subprocess.run([shutil.which(find_bash()), "-c", command], input=json.dumps(payload), capture_output=True, text=True, check=False,
                              env={"PATH": str(path), "HOME": str(tmp_path), "CLAUDE_PLUGIN_ROOT": str(PLAYBOOK),
                                   "CLAUDE_PROJECT_DIR": str(project)}).returncode

    only_python3, nothing = tmp_path / "bin", tmp_path / "empty"
    only_python3.mkdir()
    nothing.mkdir()
    (only_python3 / "python3").symlink_to(sys.executable)
    assert len(guards) == 3
    assert [run(c, only_python3) for c in guards] == [0, 0, 0]
    assert [run(c, nothing) for c in guards] == [2, 2, 2]  # still closed when Python is missing
    commands = [h["command"] for groups in config.values() for group in groups for h in group["hooks"]]
    assert all(c.startswith('"$(command -v python || command -v python3)" ') for c in commands)


def test_every_skill_an_agent_loads_is_allowed_and_the_agent_has_the_tool() -> None:
    used = set()
    for agent in (PLAYBOOK / "agents").glob("*.md"):
        text = agent.read_text(encoding="utf-8")
        named = set(re.findall(r"`(superpowers:[a-z-]+)`", text))
        assert bool(named) is bool(re.search(r"^tools:.*\bSkill\b", text, re.MULTILINE)), agent.name
        used |= named
    assert used and {f"Skill({name})" for name in used} == {r for r in TEMPLATE["permissions"]["allow"] if r.startswith("Skill(")}
    left = [p for p in PLAYBOOK.rglob("*") if p.suffix in {".md", ".sh", ".template"}
            and "SUPERPOWERS_SKILLS_DIR" in p.read_text(encoding="utf-8")]
    assert [p.name for p in left] == ["PORTING.md.template"]  # says an old line does nothing


# ── A project that uses it ───────────────────────────────────────────────────
def test_the_project_keeps_only_its_configuration(project: Path) -> None:
    assert files(project) == {"CLAUDE.md", ".worktreeinclude", ".claude/settings.json", ".claude/project.env",
                              ".claude/.gitignore", *(f".claude/rules/{p.name}" for p in (PLAYBOOK / "rules").glob("*.md"))}
    settings = load(project / ".claude" / "settings.json")
    assert "hooks" not in settings and settings["enabledPlugins"] == {"dev-team@dev-team-public": True}
    assert settings["permissions"]["deny"] == TEMPLATE["permissions"]["deny"]
    assert settings["permissions"]["ask"] == TEMPLATE["permissions"]["ask"]
    assert "PORTING.md §" not in (project / "CLAUDE.md").read_text(encoding="utf-8")


def test_verbs_and_scripts_reach_bash(project: Path, tmp_path: Path) -> None:
    env_file = tmp_path / "env"
    done = hook("load_env.py", project, {"hook_event_name": "SessionStart"}, CLAUDE_ENV_FILE=str(env_file))
    assert (done.returncode, done.stdout) == (0, "")
    script = (f'. "{env_file.as_posix()}"; tracker_create_issue --title T --body B --type feature --priority low '
              '--role pm --state needs-grooming; dev_team breaker.py status; echo "$?"; dev_team ../hooks/x.py; echo "$?"')
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DEV_TEAM", "TRACKER"))}
    out = subprocess.run([find_bash(), "-c", script], cwd=project, capture_output=True, text=True, check=False, env=env)
    lines = out.stdout.splitlines()
    assert lines[0] == "#001" and lines[-2:] == ["0", "2"], out
    assert (project / "tracker" / "001-t.todo.md").is_file()


def test_a_project_not_set_up_is_left_alone(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_a(): assert False\n", encoding="utf-8")
    env_file = tmp_path / "env"
    for name in ("load_env.py", "stop_pytest.py", "model_sentinel.py"):
        done = hook(name, tmp_path, {"hook_event_name": "Stop", "model": "x"}, CLAUDE_ENV_FILE=str(env_file))
        assert (done.returncode, done.stdout) == (0, ""), name
    assert files(tmp_path) == {"tests/test_a.py"}


def test_old_copies_are_reported(project: Path) -> None:
    (project / ".claude" / "env.sh").write_text("", encoding="utf-8")
    assert "migrate_to_plugin.py" in json.loads(hook("load_env.py", project, {}).stdout)["systemMessage"]


@pytest.mark.parametrize("role", ["dev-team:software-engineer", "dev-team:oncall-engineer", None])
def test_nobody_changes_the_plugin_itself(project: Path, role: str | None) -> None:
    target = (PLAYBOOK / "hooks" / "guard_bash.py").as_posix()
    bash = hook("guard_oracle.py", project, {"tool_name": "Bash", "agent_type": role, "tool_input": {"command": f"echo x > '{target}'"}})
    assert bash.returncode == 2 and "plugin itself" in bash.stderr
    if role:
        write = hook("guard_write_scope.py", project, {"tool_name": "Write", "agent_type": role, "tool_input": {"file_path": target}})
        assert write.returncode == 2


def test_the_launcher_asks_for_the_plugin_agent(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[run_headless.RunConfig] = []
    monkeypatch.setattr(run_headless, "run", lambda _p, cfg, *_: seen.append(cfg) or (_ for _ in ()).throw(SystemExit(0)))
    monkeypatch.setenv("DEV_TEAM_PLUGIN_DIRS", "/opt/superpowers")
    monkeypatch.chdir(project)
    for _ in range(2):
        with pytest.raises(SystemExit):
            run_headless.main(["--agent", "tester", "x"])
        (project / ".claude" / "agents").mkdir(exist_ok=True)  # second time: the project's own agent wins
        (project / ".claude" / "agents" / "tester.md").write_text("---\nmodel: haiku\n---\n", encoding="utf-8")
    plugin, own = (" ".join(c.command()) for c in seen)
    assert f"--plugin-dir {PLAYBOOK} --plugin-dir /opt/superpowers --agent dev-team:tester" in plugin and "--model sonnet" in plugin
    assert "--plugin-dir" not in own and "--agent tester" in own and "--model haiku" in own


# ── Migration ────────────────────────────────────────────────────────────────
@pytest.fixture
def copied(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A project with copied files, all known, plus things of its own."""
    root = tmp_path / "old"
    run_init(root)
    known = frozenset(migrate_to_plugin.blob_id(migrate_to_plugin.content(root / n)) for n in files(root))
    monkeypatch.setattr(migrate_to_plugin, "known_blobs", lambda: known)
    settings = load(root / ".claude" / "settings.json")
    settings["permissions"]["allow"].append("Bash(make *)")
    settings["hooks"]["Stop"].append({"hooks": [{"type": "command", "command": "python mine.py"}]})
    (root / ".claude" / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    (root / ".claude" / "agents" / "my-agent.md").write_text("mine\n", encoding="utf-8")
    commit(root)
    return root


def test_migration_moves_the_copies_and_keeps_the_rest(copied: Path, tmp_path: Path) -> None:
    before, backup = files(copied), tmp_path / "backup"
    assert migrate_to_plugin.main([str(copied)]) == 0
    assert files(copied) == before and git(copied, "status", "--porcelain") == ""  # report only
    assert migrate_to_plugin.main([str(copied), "--apply", "--backup", str(backup)]) == 0
    after = files(copied)
    assert after | files(backup) == before
    assert not [f for f in after if f.startswith((".claude/hooks/", ".claude/scripts/", ".claude/lib/", ".claude/skills/"))]
    assert {".claude/agents/my-agent.md", "CLAUDE.md", ".claude/project.env", ".claude/write-scopes.json",
            ".claude/oracles.txt", ".claude/rules/general.md"} <= after
    settings = load(copied / ".claude" / "settings.json")
    assert settings["hooks"] == {"Stop": [{"hooks": [{"type": "command", "command": "python mine.py"}]}]}
    assert {"Bash(make *)", "Bash(dev_team *)"} <= set(settings["permissions"]["allow"])
    assert migrate_to_plugin.plugin_settings(settings) == settings  # a second run changes nothing


def test_migration_retires_agent_variant_and_refreshes_untouched_rules(copied: Path, tmp_path: Path,
                                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    rules = copied / ".claude" / "rules"
    current = (rules / "general.md").read_bytes()
    (rules / "general.md").write_text("an older version\n", encoding="utf-8")
    (rules / "python.md").write_text("ours\n", encoding="utf-8")
    known = migrate_to_plugin.known_blobs() | {migrate_to_plugin.blob_id(b"an older version\n")}
    monkeypatch.setattr(migrate_to_plugin, "known_blobs", lambda: known)
    claude_md = copied / "CLAUDE.md"
    text = claude_md.read_text(encoding="utf-8")
    claude_md.write_text(text.replace("tracker: file\n", "tracker: file\nagent_variant: github\n"), encoding="utf-8")
    commit(copied)
    assert migrate_to_plugin.main([str(copied)]) == 0
    assert "agent_variant" in claude_md.read_text(encoding="utf-8")  # a report writes nothing
    backup = tmp_path / "backup"
    assert migrate_to_plugin.main([str(copied), "--apply", "--backup", str(backup)]) == 0
    assert claude_md.read_text(encoding="utf-8") == text
    assert (rules / "general.md").read_bytes() == current
    assert (rules / "python.md").read_text(encoding="utf-8") == "ours\n"
    assert "agent_variant" in (backup / "CLAUDE.md").read_text(encoding="utf-8")


def test_migration_refuses_customised_files_and_dirty_trees(copied: Path, tmp_path: Path) -> None:
    (copied / ".claude" / "agents" / "tester.md").write_text("customised\n", encoding="utf-8")
    before = files(copied)
    assert migrate_to_plugin.main([str(copied), "--apply", "--backup", str(tmp_path / "b")]) == 1
    git(copied, "checkout", "--", ".")
    (copied / "wip.txt").write_text("x", encoding="utf-8")
    with pytest.raises(SystemExit):
        migrate_to_plugin.main([str(copied), "--apply", "--backup", str(tmp_path / "b")])
    assert files(copied) == before | {"wip.txt"} and not (tmp_path / "b").exists()


def test_a_copied_project_still_works_without_the_plugin(tmp_path: Path) -> None:
    root = tmp_path / "copied"
    run_init(root)
    out = subprocess.run([find_bash(), "-c", "source .claude/env.sh 2>/dev/null; dev_team breaker.py status"], cwd=root,
                         capture_output=True, text=True, check=False,
                         env={k: v for k, v in os.environ.items() if not k.startswith("DEV_TEAM")})
    assert out.returncode == 0, out
    assert shutil.which("git") and not (root / ".claude" / "skills" / "init").exists()
