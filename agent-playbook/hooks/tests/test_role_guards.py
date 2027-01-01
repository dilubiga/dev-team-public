"""The role guards as settings.json runs them: one hook for everyone, the role read from ``agent_type``."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS_DIR = Path(__file__).resolve().parents[1]
PLAYBOOK = HOOKS_DIR.parent
sys.path.insert(0, str(HOOKS_DIR))

from _hooklib import TEAM_ROLES, relative_to_project
from guard_bash import check_command, check_scope
from guard_write_scope import DEFAULT_SCOPES, load_scope

SETTINGS = json.loads((PLAYBOOK / "templates" / "settings.json.template").read_text(encoding="utf-8"))
PM, SWE, QA, TW, ONCALL = ("product-manager", "software-engineer", "tester", "technical-writer", "oncall-engineer")
READERS = ("product-manager", "qa-reviewer", "refactoring-reviewer")


def call(project: Path, tool: str, tool_input: dict, agent: object = None, cwd: Path | None = None) -> str:
    """Decision of the hook registered for `tool`: allow, ask or deny."""
    data = json.loads((HOOKS_DIR / "tests" / "payloads" / "PreToolUse.json").read_text(encoding="utf-8"))
    data |= {"cwd": str(cwd or project), "tool_name": tool, "tool_input": tool_input}
    if agent is not None:
        data["agent_type"] = agent
    hook = "guard_bash.py" if tool == "Bash" else "guard_write_scope.py"
    proc = subprocess.run([sys.executable, str(HOOKS_DIR / hook)], input=json.dumps(data), capture_output=True,
                          text=True, check=False, env={**os.environ, "CLAUDE_PROJECT_DIR": str(project)})
    assert proc.returncode in (0, 2), proc.stderr
    if proc.returncode == 2:
        assert proc.stderr.startswith("[guard:")
        return "deny"
    return json.loads(proc.stdout)["hookSpecificOutput"]["permissionDecision"] if proc.stdout else "allow"


def write(project: Path, rel: str, agent: object, tool: str = "Write") -> str:
    key = "notebook_path" if tool == "NotebookEdit" else "file_path"
    return call(project, tool, {key: str(project / rel)}, agent)


def bash(project: Path, command: str, agent: object = None) -> str:
    return call(project, "Bash", {"command": command}, agent)


# ── Wiring ───────────────────────────────────────────────────────────────────
def test_guards_are_registered_once_and_fail_closed() -> None:
    hooks = {m["matcher"]: [h["command"] for h in m["hooks"]] for m in SETTINGS["hooks"]["PreToolUse"]}
    assert any("guard_bash.py" in c for c in hooks["Bash"])
    assert any("guard_write_scope.py" in c for c in hooks["Write|Edit|NotebookEdit"])
    assert all(c.endswith("|| exit 2") and "--role" not in c for commands in hooks.values() for c in commands)


def test_roles_match_the_agents_and_the_template() -> None:
    assert {p.stem for p in (PLAYBOOK / "agents").glob("*.md")} == TEAM_ROLES == set(DEFAULT_SCOPES)
    template = json.loads((PLAYBOOK / "templates" / "write-scopes.json.template").read_text(encoding="utf-8"))
    assert template == DEFAULT_SCOPES


# ── Only the team's roles are limited ────────────────────────────────────────
@pytest.mark.parametrize("agent", [None, "", "Explore", "general-purpose", "my-agent", "other-plugin:tester", 7])
def test_other_sessions_and_agents_are_left_alone(tmp_path: Path, agent: object) -> None:
    assert bash(tmp_path, "git commit -m x && gh pr list && echo x > src/a.py", agent) == "allow"
    assert write(tmp_path, "pyproject.toml", agent) == "allow"


@pytest.mark.parametrize("agent", [SWE, f"dev-team:{SWE}"])
def test_plugin_name_is_the_same_role(tmp_path: Path, agent: str) -> None:
    assert bash(tmp_path, "git commit -m x", agent) == "deny"
    assert write(tmp_path, "pyproject.toml", agent) == "deny"
    assert write(tmp_path, "src/a.py", agent) == "allow"


# ── Commit and push ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("role", [PM, SWE, QA, TW])
@pytest.mark.parametrize("command", ["git commit -m x", "git add a && git -c a=b commit -am x", "git merge dev",
                                     "bash -c 'git commit -m x'", "git cherry-pick abc", "git push"])
def test_only_oncall_commits_and_nobody_pushes_alone(tmp_path: Path, role: str, command: str) -> None:
    assert bash(tmp_path, command, role) == "deny"


def test_oncall_commits_and_asks_before_push(tmp_path: Path) -> None:
    assert bash(tmp_path, "git commit -m x", ONCALL) == "allow"
    assert bash(tmp_path, "git checkout -b develop && git stash", ONCALL) == "allow"
    assert bash(tmp_path, "git push -u origin develop", ONCALL) == "ask"


@pytest.mark.parametrize("role", [PM, SWE, QA, TW, ONCALL])
@pytest.mark.parametrize("path", ["~/.claude.json", "$HOME/.claude.json", "/home/dev/.claude.json",
                                  "~/.claude/.credentials.json"])
def test_claude_login_is_never_read(tmp_path: Path, role: str, path: str) -> None:
    assert bash(tmp_path, f"cat {path}", role) == "deny"
    assert {"Read(~/.claude.json)", "Read(~/.claude/.credentials.json)"} <= set(SETTINGS["permissions"]["deny"])


# ── Write scopes, through the file tools and through the shell ───────────────
ALLOWED = [(SWE, "src/a.py"), (SWE, "tests/test_a.py"), (SWE, "tests/conftest.py"), (QA, "tests/spec/test_a.py"),
           (TW, "_docs/theory/bs.md"), (TW, "_docs/README.md"), (ONCALL, ".gitignore"), (ONCALL, "requirements-ci.txt"),
           (ONCALL, "pyproject.toml"), (ONCALL, ".github/dependabot.yml"), (ONCALL, ".claude/project.env")]
REFUSED = [(SWE, "pyproject.toml"), (SWE, "pkg/ruff.toml"), (SWE, "pytest.ini"), (SWE, ".pre-commit-config.yaml"),
           (QA, "src/a.py"), (QA, "pyproject.toml"), (TW, "src/a.py"), (TW, "README.md"), (TW, "_docs/PROCESS.md"),
           (TW, "_docs/GITHUB-TRACKER-GUIDE.md"), (ONCALL, "src/a.py"), (ONCALL, "src/pkg/pyproject.toml"),
           (ONCALL, "tests/test_a.py"), (ONCALL, "tests/requirements.txt"), (ONCALL, ".claude/hooks/x.py"),
           (ONCALL, ".claude/settings.json"), *((r, "tracker/x.md") for r in READERS)]


@pytest.mark.parametrize(("role", "rel"), ALLOWED)
def test_writes_in_scope(tmp_path: Path, role: str, rel: str) -> None:
    assert write(tmp_path, rel, role) == write(tmp_path, rel, role, "Edit") == "allow"


@pytest.mark.parametrize(("role", "rel"), REFUSED)
def test_writes_out_of_scope(tmp_path: Path, role: str, rel: str) -> None:
    assert write(tmp_path, rel, role) == write(tmp_path, rel, role, "NotebookEdit") == "deny"
    assert bash(tmp_path, f"echo x > {rel}", role) == "deny"


@pytest.mark.parametrize(("role", "command"), [
    (SWE, "sed -i s/a/b/ pyproject.toml"), (SWE, "cp /tmp/x ruff.toml"), (SWE, "cd pkg && rm pytest.ini"),
    (SWE, "git mv pyproject.toml old.toml"), (SWE, "git checkout main -- pyproject.toml"),
    (QA, "sed -i s/a/b/ src/a.py"), (QA, "rm -rf src"), (QA, "echo x | tee src/a.py"), (QA, "make &> src/log"),
    (QA, "sed -i -e s/a/b/ src/a.py"), (QA, "sed -Ei s/a/b/ src/a.py"), (QA, "sed -i.bak 's/a/b/;s/c/d/' tests/a.py src/a.py"),
    (QA, "sed --expression=s/a/b/ -i src/a.py"), (QA, "perl -pi -e s/a/b/ src/a.py"), (QA, "perl -pie s/a/b/ src/a.py"),
    (ONCALL, "rm -r tests"), (ONCALL, "git restore src/a.py"), (PM, "echo x >> notes.md")])
def test_shell_writes_out_of_scope(tmp_path: Path, role: str, command: str) -> None:
    assert bash(tmp_path, command, role) == "deny"


@pytest.mark.parametrize(("role", "command"), [
    (SWE, "mv src/a.py src/b.py && git add src"), (SWE, "git apply .claude/handoff/issue-7.patch && git status"),
    (QA, "run_pytest -q > /tmp/out.txt 2>&1"), (QA, "cp a.py tests"), (QA, "rm -rf .pytest_cache build"),
    (QA, 'T=$(mktemp); echo x > "$T"'), (QA, "tracker_comment_issue --id 7 --body '> quoted\n> text'"),
    (PM, "git log --oneline 2>/dev/null | head"), (ONCALL, "git restore --staged src/a.py"),
    (QA, "sed -i 's/x[0];/y/;s/src/lib/' tests/acceptance/issue_1.py"), (QA, "sed -E -i -e 's/(a)/b/' tests/a.py"),
    (QA, "sed -n '1,5p' src/a.py"), (QA, "perl -i -pe 's/a/b/;' tests/a.py"),
    (ONCALL, "rm ''"), (TW, "cat src/a.py"),
    # Seen on a real run: the PM was refused `2>&1` (read as a program `1`) and `sed -n`.
    (PM, "ls -la src 2>&1; sed -n 1,5p README.md; grep -n x README.md"), (PM, "sed -n '10,$p' a.md"),
    (TW, "grep -rn x _docs >&2"), (PM, "grep '2>&1' a.md"), (PM, 'echo "a 2>&1 b" 2>&1')])
def test_normal_shell_work_goes_through(tmp_path: Path, role: str, command: str) -> None:
    assert bash(tmp_path, command, role) == "allow"


@pytest.mark.parametrize("command", [
    "sed -i s/a/b/ a.md", "sed -n 1w/tmp/x a.md", "sed -n s/a/b/p a.md", "sed -n -i 1p a.md", "sed 1p a.md",
    "sed -n 1e/bin/sh a.md", "ls 2>&1 & python x.py", "ls 2>&1; python x.py"])
def test_read_only_roles_get_no_writing_sed_nor_a_program_behind_a_redirect(tmp_path: Path, command: str) -> None:
    assert bash(tmp_path, command, PM) == "deny"


def test_outside_the_project(tmp_path: Path) -> None:
    project = tmp_path / "p"
    project.mkdir()
    assert write(project, "../other/_docs/x.md", TW) == "deny"


@pytest.mark.parametrize("role", sorted(TEAM_ROLES))
def test_no_command_of_a_role_prompt_is_denied(tmp_path: Path, role: str) -> None:
    """A guard that refuses what the prompt asks for stops the pipeline."""
    text = (PLAYBOOK / "agents" / f"{role}.md").read_text(encoding="utf-8")
    for block in re.findall(r"^ *```bash\n(.*?)^ *```", text, re.DOTALL | re.MULTILINE):
        lines = [line for line in block.splitlines() if not line.lstrip().startswith("#")]
        command = "\n".join(lines).replace("\\\n", " ")
        verdict = check_command(command, role)
        assert verdict is None or verdict.decision == "ask", command
        assert check_scope(command, tmp_path, tmp_path, load_scope(tmp_path, role)) is None, command


@pytest.mark.parametrize("command", ["true || { gh issue list; }", "if gh pr view; then echo x; fi", "! git push",
                                     "while true; do git commit -m x; done"])
def test_shell_syntax_hides_nothing(tmp_path: Path, command: str) -> None:
    assert bash(tmp_path, command, SWE) == "deny"


# ── In the SWE's worktree the same paths apply ───────────────────────────────
def test_worktree_paths_are_project_paths(tmp_path: Path) -> None:
    copy = tmp_path / ".claude" / "worktrees" / "agent-1"
    copy.mkdir(parents=True)
    assert write(copy, "src/a.py", SWE) == "allow"  # session started in the worktree
    assert call(tmp_path, "Edit", {"file_path": str(copy / "src/a.py")}, SWE, cwd=copy) == "allow"
    assert call(tmp_path, "Edit", {"file_path": str(copy / "pyproject.toml")}, SWE, cwd=copy) == "deny"
    assert call(tmp_path, "Bash", {"command": "echo x > pyproject.toml"}, SWE, cwd=copy) == "deny"
    assert relative_to_project("tests/golden/a.json", tmp_path, copy) == "tests/golden/a.json"
    assert relative_to_project(".claude/worktrees/agent-1", tmp_path, tmp_path) == ".claude/worktrees/agent-1"


# ── The project's own file ───────────────────────────────────────────────────
@pytest.fixture
def scopes(tmp_path: Path) -> Path:
    (tmp_path / ".claude").mkdir()
    return tmp_path / ".claude" / "write-scopes.json"


def test_project_file_wins_and_missing_roles_keep_the_default(tmp_path: Path, scopes: Path) -> None:
    scopes.write_text(json.dumps({QA: {"allow": ["spec/**"]}, SWE: {"deny": ["vendor/**"]}}), encoding="utf-8")
    assert write(tmp_path, "spec/a.rb", QA) == "allow" and write(tmp_path, "tests/test_a.py", QA) == "deny"
    assert write(tmp_path, "pyproject.toml", SWE) == "allow" and bash(tmp_path, "rm -rf vendor", SWE) == "deny"
    assert write(tmp_path, "src/a.py", TW) == "deny"


@pytest.mark.parametrize("text", ["{", "[]", '{"tester": []}', '{"tester": {"alow": []}}', '{"tester": {"allow": "x"}}'])
def test_broken_file_blocks_the_role_only(tmp_path: Path, scopes: Path, text: str) -> None:
    scopes.write_text(text, encoding="utf-8")
    assert write(tmp_path, "tests/test_a.py", QA) == "deny" and bash(tmp_path, "ls", QA) == "deny"
    assert write(tmp_path, "src/a.py", None) == "allow" and bash(tmp_path, "ls") == "allow"


HEREDOC = re.compile(r"<<'(\w+)'\n.*?^ *\1$", re.DOTALL | re.MULTILINE)
QUOTED_HEADING = re.compile(r""""[^"]*\n\s*#|--(body|comment) ["']#""")


@pytest.mark.parametrize("path", [*(PLAYBOOK / "agents").glob("*.md"), PLAYBOOK / "skills" / "execute" / "SKILL.md"],
                         ids=lambda p: p.stem)
def test_no_prompt_shows_a_form_that_claude_code_refuses(path: Path) -> None:
    """"A line starting with # inside quotes", "A quote after an opening brace": one refusal marks the run as blocked."""
    for line_or_block in re.findall(r"^ *(```+)bash\n(.*?)^ *\1", path.read_text(encoding="utf-8"),
                                    re.DOTALL | re.MULTILINE):
        for command in re.findall(r"--(?:body|comment) .*", HEREDOC.sub("", line_or_block[1]), re.DOTALL):
            assert not QUOTED_HEADING.match(command), command
    assert not re.search(r"""--(body|comment) ["']#|\|\| *\{""", path.read_text(encoding="utf-8"))
