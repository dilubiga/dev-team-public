"""init-project.sh on an empty folder, then upgrade_project.py on an older project."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))

import upgrade_project
from playbook_init import PLAYBOOK, run_init


def git(cwd: Path, *args: str) -> str:
    cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.autocrlf=false", *args]
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=True).stdout


def commit(project: Path) -> None:
    git(project, "init", "-q")
    git(project, "add", "-A")
    git(project, "commit", "-qm", "init")


def snapshot(project: Path) -> dict[str, bytes]:
    return {p.relative_to(project).as_posix(): p.read_bytes() for p in project.rglob("*")
            if p.is_file() and ".git/" not in p.as_posix()}


@pytest.fixture(scope="module")
def fresh(tmp_path_factory: pytest.TempPathFactory) -> Path:
    project = tmp_path_factory.mktemp("fresh")
    run_init(project)
    commit(project)
    return project


def test_every_part_of_the_team_is_deployed(fresh: Path) -> None:
    files = snapshot(fresh)
    for folder, suffix in (("agents", ".md"), ("rules", ".md")):
        for source in (PLAYBOOK / folder).glob(f"*{suffix}"):
            assert f".claude/{folder}/{source.name}" in files
    for source in (PLAYBOOK / "hooks").glob("*.py"):
        assert f".claude/hooks/{source.name}" in files
    for name in ("execute", "verify"):
        assert f".claude/skills/{name}/SKILL.md" in files
    assert not [f for f in files if f.startswith(".claude/commands/") or f.endswith(".sh") and "/hooks/" in f]
    assert {".worktreeinclude", ".claude/oracles.txt", ".claude/.gitignore", ".github/copilot-instructions.md",
            ".claude/write-scopes.json", ".github/CODEOWNERS"} <= set(files)


def test_every_script_named_in_the_project_exists(fresh: Path) -> None:
    named = {r for n, d in snapshot(fresh).items() if n.endswith(".md") for r in re.findall(r"dev_team (\w+\.py)", d.decode())}
    assert "run_headless.py" in named and all((fresh / ".claude" / "scripts" / n).is_file() for n in named)
    missing = {(name, ref) for name, data in snapshot(fresh).items() if not name.startswith(".claude/lib/")
               for ref in re.findall(r"\.claude/(?:hooks|scripts)/\w+\.(?:py|sh)", data.decode("utf-8"))
               if not (fresh / ref).is_file()}
    assert not missing


def test_claude_md_is_short_with_compact_instructions(fresh: Path) -> None:
    text = (fresh / "CLAUDE.md").read_text(encoding="utf-8")
    assert len(text.splitlines()) < 150
    assert "# Compact instructions" in text and "Paste the contents of ONE" not in text


def test_empty_project_passes_verify_and_can_stop(fresh: Path) -> None:
    proc = subprocess.run([sys.executable, ".claude/scripts/verify.py"], cwd=fresh, capture_output=True, text=True,
                          check=False)
    verdict = json.loads(proc.stdout)
    assert (proc.returncode, verdict["verdict"]) == (0, "OK")
    assert len(verdict["skipped"]) >= 2  # no tests, no oracle: said, not hidden
    stop = subprocess.run([sys.executable, ".claude/hooks/stop_pytest.py"], cwd=fresh, check=False,
                          input=json.dumps({"hook_event_name": "Stop", "stop_hook_active": False, "cwd": str(fresh)}),
                          text=True, env={**os.environ, "CLAUDE_PROJECT_DIR": str(fresh)})
    assert stop.returncode == 0
    assert git(fresh, "status", "--porcelain") == ""


def test_second_run_changes_nothing_and_keeps_edits(fresh: Path) -> None:
    (fresh / "CLAUDE.md").write_text("mine\n", encoding="utf-8")
    before = snapshot(fresh)
    run_init(fresh)
    assert snapshot(fresh) == before
    git(fresh, "checkout", "--", "CLAUDE.md")


@pytest.fixture
def old(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Missing hook, one never-customised old file, one customised file, project-owned files."""
    project = tmp_path / "old"
    project.mkdir()
    run_init(project)
    (project / ".claude" / "hooks" / "model_sentinel.py").unlink()
    (project / ".claude" / "settings.json").write_text('{"old": "version"}\n', encoding="utf-8", newline="\r\n")
    (project / ".claude" / "agents" / "tester.md").write_text("customised\n", encoding="utf-8")
    (project / "CLAUDE.md").write_text("old template\n", encoding="utf-8")
    (project / ".claude" / "hooks" / "guard-bash.sh").write_text("#!/bin/sh\n", encoding="utf-8")
    commit(project)
    history = {upgrade_project.blob_id(b) for b in (b'{"old": "version"}\n', b"old template\n")}
    monkeypatch.setattr(upgrade_project, "known_blobs", lambda: frozenset(history))
    return project


def test_upgrade_replaces_only_untouched_files(old: Path, tmp_path: Path) -> None:
    before = snapshot(old)
    assert upgrade_project.main([str(old), "--reference", str(tmp_path / "ref1")]) == 0
    assert snapshot(old) == before  # report only
    assert upgrade_project.main([str(old), "--apply", "--reference", str(tmp_path / "ref2")]) == 0
    after = snapshot(old)
    assert {n for n in after if after[n] != before.get(n)} == {".claude/hooks/model_sentinel.py", ".claude/settings.json"}
    assert before.keys() <= after.keys()  # nothing deleted


def test_agents_wait_for_the_settings_that_carry_their_guards(old: Path, tmp_path: Path,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    """New agent files have no guard of their own: never install them before settings.json is merged."""
    agent = old / ".claude" / "agents" / "product-manager.md"
    agent.write_text("old agent\n", encoding="utf-8")
    known = upgrade_project.blob_id(b"old agent\n")
    run_init(tmp_path / "ref")
    waiting = upgrade_project.make_plan(old, tmp_path / "ref", frozenset({known}))
    assert {".claude/settings.json", ".claude/agents/product-manager.md"} <= set(waiting.review)
    (old / ".claude" / "settings.json").write_bytes((tmp_path / "ref" / ".claude" / "settings.json").read_bytes())
    assert ".claude/agents/product-manager.md" in upgrade_project.make_plan(
        old, tmp_path / "ref", frozenset({known})).replace


def test_existing_code_owners_are_kept(tmp_path: Path) -> None:
    (tmp_path / "CODEOWNERS").write_text("* @me\n", encoding="utf-8")
    run_init(tmp_path)
    assert not (tmp_path / ".github" / "CODEOWNERS").exists()


def test_upgrade_takes_only_the_retired_line_out_of_claude_md(old: Path, tmp_path: Path) -> None:
    path = old / "CLAUDE.md"
    path.write_bytes(b"# Mine\r\ntracker: azure-boards\r\nagent_variant: github\r\nbatch_size: 5\r\n")
    subprocess.run(["git", "add", "-A"], cwd=old, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "x"],
                   cwd=old, check=True)
    assert upgrade_project.main([str(old), "--apply", "--reference", str(tmp_path / "ref")]) == 0
    assert path.read_bytes() == b"# Mine\r\ntracker: azure-boards\r\nbatch_size: 5\r\n"


def test_upgrade_needs_a_clean_tree(old: Path, tmp_path: Path) -> None:
    (old / "wip.txt").write_text("x", encoding="utf-8")
    with pytest.raises(SystemExit):
        upgrade_project.main([str(old), "--apply", "--reference", str(tmp_path / "ref")])
