"""Tests for guard_oracle.py, stop_pytest.py and trim_output.py.

Each hook is run the way Claude Code runs it: a subprocess fed a payload on
stdin. Payloads start from the real ones captured in tests/payloads/.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS_DIR = Path(__file__).resolve().parents[1]
PAYLOADS = Path(__file__).parent / "payloads"
sys.path.insert(0, str(HOOKS_DIR))

from guard_oracle import check_command as oracle_check


def payload(event: str, **overrides: object) -> dict:
    data = json.loads((PAYLOADS / f"{event}.json").read_text())
    data.update(overrides)
    return data


def set_up(project: Path) -> None:
    """These hooks run from the plugin folder, where they only act in a project that was set up."""
    (project / ".claude").mkdir(parents=True, exist_ok=True)
    (project / ".claude" / "project.env").touch()


def run(hook: str, data: dict, project: Path, **env: str) -> subprocess.CompletedProcess[str]:
    set_up(project)
    return subprocess.run(
        [sys.executable, str(HOOKS_DIR / hook)],
        input=json.dumps(data),
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "CLAUDE_PROJECT_DIR": str(project), **env},
    )


# ── guard_oracle ─────────────────────────────────────────────────────────────
ROOT = Path("/proj")
GLOBS = ["tests/golden/**", "data/reference/*.parquet"]


@pytest.mark.parametrize(
    "command",
    [
        "sed -i 's/4.75/4.76/' tests/golden/bs_reference.json",
        "sed -i.bak -e 's/a/b/' tests/golden/x.json",
        "perl -pi -e 's/a/b/' tests/golden/x.json",
        "mv tests/golden/bs_reference.json /tmp/",
        "mv new.json tests/golden/bs_reference.json",
        "rm tests/golden/bs_reference.json",
        "rm -rf tests/golden",
        "rm -rf tests",
        "cp /tmp/fake.json tests/golden/bs_reference.json",
        "echo '{}' > tests/golden/bs_reference.json",
        "python gen.py >> tests/golden/new.json",
        "python gen.py 1>tests/golden/new.json",
        "python gen.py | tee tests/golden/out.json",
        "truncate -s 0 tests/golden/a.json",
        "git checkout -- tests/golden/bs_reference.json",
        "git restore tests/golden",
        "git rm tests/golden/a.json",
        "git checkout -- .",
        "cd tests && rm -rf golden",
        "cd tests/golden && sed -i 's/1/2/' bs_reference.json",
        "rm /proj/tests/golden/a.json",
        "rm data/reference/prices.parquet",
        "bash -c 'rm tests/golden/a.json'",
        "dd if=/dev/zero of=tests/golden/a.json count=1",
    ],
)
def test_oracle_writes_are_refused(command: str) -> None:
    assert oracle_check(command, ROOT, ROOT, GLOBS) is not None


@pytest.mark.parametrize(
    "command",
    [
        "cat tests/golden/bs_reference.json",
        "python -m pytest -q tests/",
        "cp tests/golden/bs_reference.json /tmp/copy.json",
        "sed -n 1,5p tests/golden/bs_reference.json",
        "sed -i 's/a/b/' src/bs_demo/pricing.py",
        "rm -rf build/ .pytest_cache",
        "echo hi > /tmp/out.txt",
        "python gen.py 2>&1 | tail",
        "git checkout -b feature",
        "git restore src/bs_demo/pricing.py",
        "rm data/reference/README.md",
    ],
)
def test_oracle_reads_and_other_writes_pass(command: str) -> None:
    assert oracle_check(command, ROOT, ROOT, GLOBS) is None


def test_oracle_hook_exit_2_with_reason(tmp_path: Path) -> None:
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "oracles.txt").write_text("# oracles\ntests/golden/**\n")
    data = payload("PreToolUse", cwd=str(tmp_path), tool_input={"command": "sed -i 's/1/2/' tests/golden/a.json"})

    result = run("guard_oracle.py", data, tmp_path)

    assert result.returncode == 2
    assert "tests/golden/a.json" in result.stderr and "read-only" in result.stderr


def test_oracle_hook_defaults_without_oracles_file(tmp_path: Path) -> None:
    data = payload("PreToolUse", cwd=str(tmp_path), tool_input={"command": "rm tests/golden/a.json"})
    assert run("guard_oracle.py", data, tmp_path).returncode == 2


def test_oracle_hook_allows_harmless_command(tmp_path: Path) -> None:
    data = payload("PreToolUse", cwd=str(tmp_path), tool_input={"command": "echo hello-dump"})
    result = run("guard_oracle.py", data, tmp_path)
    assert result.returncode == 0 and result.stdout == "" and result.stderr == ""


# ── stop_pytest ──────────────────────────────────────────────────────────────
def make_project(root: Path, passing: bool) -> Path:
    (root / "tests").mkdir(parents=True)
    (root / "tests" / "test_x.py").write_text(f"def test_x():\n    assert {passing}\n")
    return root


def test_stop_red_suite_blocks_with_tail(tmp_path: Path) -> None:
    project = make_project(tmp_path, passing=False)

    result = run("stop_pytest.py", payload("Stop", cwd=str(project)), project)

    assert result.returncode == 2
    assert "[stop:pytest]" in result.stderr and "assert False" in result.stderr


def test_stop_green_suite_lets_turn_end(tmp_path: Path) -> None:
    project = make_project(tmp_path, passing=True)
    assert run("stop_pytest.py", payload("Stop", cwd=str(project)), project).returncode == 0


def test_stop_hook_active_never_loops_even_when_red(tmp_path: Path) -> None:
    project = make_project(tmp_path, passing=False)
    data = payload("Stop", cwd=str(project), stop_hook_active=True)

    result = run("stop_pytest.py", data, project)

    assert result.returncode == 0 and result.stderr == ""


def test_stop_without_tests_is_a_no_op(tmp_path: Path) -> None:
    assert run("stop_pytest.py", payload("Stop", cwd=str(tmp_path)), tmp_path).returncode == 0


def test_stop_can_be_disabled(tmp_path: Path) -> None:
    project = make_project(tmp_path, passing=False)
    assert run("stop_pytest.py", payload("Stop"), project, STOP_PYTEST="0").returncode == 0


# ── trim_output ──────────────────────────────────────────────────────────────
def post(command: str, stdout: str) -> dict:
    data = payload("PostToolUse", tool_input={"command": command, "description": "x"})
    data["tool_response"] = {**data["tool_response"], "stdout": stdout}
    return data


def test_trim_keeps_last_100_lines_of_huge_pytest_output(tmp_path: Path) -> None:
    stdout = "\n".join(f"line {i}" for i in range(1, 401))

    result = run("trim_output.py", post("python -m pytest -v", stdout), tmp_path)

    out = json.loads(result.stdout)["hookSpecificOutput"]
    shown = out["updatedToolOutput"]["stdout"].splitlines()
    assert out["hookEventName"] == "PostToolUse"
    assert shown[0].startswith("[trim_output: 300 earlier lines")
    assert shown[1:] == [f"line {i}" for i in range(301, 401)]
    assert set(out["updatedToolOutput"]) >= {"stdout", "stderr", "interrupted", "isImage"}


def test_trim_shows_the_real_end_of_an_output_claude_code_cut(tmp_path: Path) -> None:
    file = tmp_path / "output.txt"
    file.write_text("".join(f"line {i}\n" for i in range(1, 2001)) + "454 passed in 9s\n", encoding="utf-8")
    data = post("run_pytest -v", "\n".join(f"line {i}" for i in range(1, 401)))
    data["tool_response"] |= {"persistedOutputPath": str(file), "persistedOutputSize": file.stat().st_size}

    updated = json.loads(run("trim_output.py", data, tmp_path).stdout)["hookSpecificOutput"]["updatedToolOutput"]
    assert updated["stdout"].endswith("line 2000\n454 passed in 9s") and str(file) in updated["stdout"]
    assert "persistedOutputPath" not in updated  # with it, Claude Code shows the first 2 KB only
    file.unlink()
    assert run("trim_output.py", data, tmp_path).stdout == ""


@pytest.mark.parametrize(
    ("command", "lines"),
    [("python -m pytest -q", 20), ("seq 1 400", 400), ("cat big.log", 1000)],
)
def test_trim_leaves_short_or_non_pytest_output_alone(tmp_path: Path, command: str, lines: int) -> None:
    stdout = "\n".join(str(i) for i in range(lines))
    result = run("trim_output.py", post(command, stdout), tmp_path)
    assert result.returncode == 0 and result.stdout == ""


@pytest.mark.parametrize("command", ["pytest -x", "run_pytest -q", "${PYTEST} -q", "source .claude/env.sh && python3 -m pytest"])
def test_trim_recognises_pytest_spellings(tmp_path: Path, command: str) -> None:
    stdout = "\n".join(str(i) for i in range(300))
    expanded = command.replace("${PYTEST}", "python -m pytest")
    assert run("trim_output.py", post(expanded, stdout), tmp_path).stdout


# ── guard_write_scope ────────────────────────────────────────────────────────
TESTER_SCOPE = ["tests/**", "**/test_*.py", "**/*_test.py", "**/conftest.py"]


def scope_run(project: Path, tool: str, file_path: str) -> subprocess.CompletedProcess[str]:
    data = payload("PreToolUse", cwd=str(project), tool_name=tool,
                   tool_input={"file_path": file_path, "content": "x"})
    args = [a for glob in TESTER_SCOPE for a in ("--allow", glob)]
    return subprocess.run(
        [sys.executable, str(HOOKS_DIR / "guard_write_scope.py"), *args],
        input=json.dumps(data), capture_output=True, text=True, check=False,
        env={**os.environ, "CLAUDE_PROJECT_DIR": str(project)},
    )


@pytest.mark.parametrize("rel", ["tests/test_spec.py", "tests/spec/test_issue_7.py", "src/pkg/test_x.py",
                                 "tests/conftest.py", "pkg/conftest.py"])
def test_write_scope_allows_test_files(tmp_path: Path, rel: str) -> None:
    assert scope_run(tmp_path, "Write", str(tmp_path / rel)).returncode == 0


@pytest.mark.parametrize("rel", ["src/bs_demo/pricing.py", "pyproject.toml", "CLAUDE.md", ".claude/settings.json"])
def test_write_scope_refuses_source_files(tmp_path: Path, rel: str) -> None:
    result = scope_run(tmp_path, "Edit", str(tmp_path / rel))
    assert result.returncode == 2 and "write scope" in result.stderr


def test_write_scope_refuses_outside_project(tmp_path: Path) -> None:
    result = scope_run(tmp_path / "proj", "Write", "/etc/test_x.py")
    assert result.returncode == 2 and "outside the project" in result.stderr


def test_write_scope_resolves_relative_paths_against_cwd(tmp_path: Path) -> None:
    assert scope_run(tmp_path, "Write", "tests/test_rel.py").returncode == 0
    assert scope_run(tmp_path, "Write", "../tests/test_escape.py").returncode == 2


# ── guard_oracle: agent/CI/editor configuration (persistence vectors) ────────
@pytest.mark.parametrize("command", [
    "echo '{\"hooks\":{}}' > .claude/settings.json", "echo x >> .claude/settings.local.json",
    "cp /tmp/evil.py .claude/hooks/guard_bash.py", "rm -rf .claude/hooks", "sed -i 's/a/b/' .claude/agents/tester.md",
    "mv evil.json .mcp.json", "cp x.yml .github/workflows/", "tee .github/workflows/discussion.yaml",
    "echo '{}' > .vscode/tasks.json", "git checkout -- .mcp.json", "echo token >> .npmrc",
    "sed -i '1i run this' CLAUDE.md",
])
def test_config_writes_refused_even_with_empty_oracles(tmp_path: Path, command: str) -> None:
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "oracles.txt").write_text("# nothing listed\n")
    data = payload("PreToolUse", cwd=str(tmp_path), tool_input={"command": command})
    result = run("guard_oracle.py", data, tmp_path)
    assert result.returncode == 2 and "[guard:config]" in result.stderr


@pytest.mark.parametrize("command", ["cat .claude/settings.json", "git diff .github/workflows/ci.yml",
                                     "ls .claude/hooks", "echo hi > notes.md", "git add .claude/review"])
def test_config_reads_allowed(tmp_path: Path, command: str) -> None:
    data = payload("PreToolUse", cwd=str(tmp_path), tool_input={"command": command})
    assert run("guard_oracle.py", data, tmp_path).returncode == 0


def test_settings_template_denies_file_tool_writes_to_config() -> None:
    from guard_oracle import AGENT_CONFIG_GLOBS

    deny = json.loads((HOOKS_DIR.parent / "templates" / "settings.json.template").read_text())["permissions"]["deny"]
    for glob in AGENT_CONFIG_GLOBS:
        assert f"Edit(./{glob})" in deny  # Edit rules cover every file-editing tool, Write included
