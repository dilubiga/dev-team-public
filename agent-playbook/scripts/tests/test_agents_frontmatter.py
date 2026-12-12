"""The generated agents/*.md frontmatter is valid YAML and matches the role policy."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

AGENTS = Path(__file__).resolve().parents[2] / "agents"
EFFORTS = {"low", "medium", "high", "xhigh", "max"}
MODELS = {"haiku", "sonnet", "opus", "fable"}


def frontmatter(role: str) -> dict:
    text = (AGENTS / f"{role}.md").read_text(encoding="utf-8")
    return yaml.safe_load(text.split("---")[1])


ROLES = sorted(p.stem for p in AGENTS.glob("*.md"))


def test_seven_roles() -> None:
    assert ROLES == ["oncall-engineer", "product-manager", "qa-reviewer", "refactoring-reviewer",
                     "software-engineer", "technical-writer", "tester"]


@pytest.mark.parametrize("role", ROLES)
def test_explicit_model_and_effort(role: str) -> None:
    data = frontmatter(role)
    assert data["name"] == role
    assert data["model"] in MODELS  # never "inherit"
    assert data["effort"] in EFFORTS


def test_qa_reviewer_cannot_write_or_execute() -> None:
    data = frontmatter("qa-reviewer")
    assert {t.strip() for t in data["tools"].split(",")} == {"Read", "Grep", "Glob"}
    assert data["model"] == "haiku"
    assert "hooks" not in data  # no Bash, so no Bash guard needed


def test_only_swe_is_isolated() -> None:
    assert {r for r in ROLES if frontmatter(r).get("isolation")} == {"software-engineer"}
    assert frontmatter("software-engineer")["isolation"] == "worktree"


@pytest.mark.parametrize("role", [r for r in ROLES if r != "qa-reviewer"])
def test_bash_roles_have_fail_closed_python_guard(role: str) -> None:
    bash = [m for m in frontmatter(role)["hooks"]["PreToolUse"] if m["matcher"] == "Bash"]
    command = bash[0]["hooks"][0]["command"]
    assert command.startswith("python ") and f"guard_bash.py\" --role {role}" in command
    assert command.endswith("|| exit 2")


def test_tester_writes_only_tests_with_literal_globs() -> None:
    hooks = frontmatter("tester")["hooks"]["PreToolUse"]
    command = next(m for m in hooks if m["matcher"] == "Write|Edit")["hooks"][0]["command"]
    for glob in ("tests/**", "**/test_*.py", "**/*_test.py", "**/conftest.py"):
        assert f"--allow '{glob}'" in command
