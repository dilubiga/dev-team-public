"""The generated agents/*.md frontmatter is valid YAML and matches the role policy."""

from __future__ import annotations

import re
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


def tools(role: str) -> set[str]:
    return {t.strip() for t in frontmatter(role)["tools"].split(",")}


@pytest.mark.parametrize("role", ["qa-reviewer", "refactoring-reviewer"])
def test_reviewers_only_read(role: str) -> None:
    # Skill only loads instructions: it adds no tool the role does not have.
    assert tools(role) - {"Skill"} == {"Read", "Grep", "Glob"}


def test_pm_has_no_file_writing_tool() -> None:
    assert tools("product-manager") == {"Read", "Grep", "Glob", "Bash", "Skill"}


@pytest.mark.parametrize("role", ROLES)
def test_no_frontmatter_hooks(role: str) -> None:
    """A plugin's agents ignore them: the guards live in settings.json (hooks/tests/test_role_guards.py)."""
    assert "hooks" not in frontmatter(role)


def test_only_swe_is_isolated() -> None:
    assert {r for r in ROLES if frontmatter(r).get("isolation")} == {"software-engineer"}
    assert frontmatter("software-engineer")["isolation"] == "worktree"


PLAYBOOK = AGENTS.parent
PROMPTS = sorted([*AGENTS.glob("*.md"), *(PLAYBOOK / "rules").glob("*.md"), *(PLAYBOOK / "skills").glob("*/SKILL.md"),
                  PLAYBOOK / "process" / "PROCESS.md"])


@pytest.mark.parametrize("path", PROMPTS, ids=lambda p: p.relative_to(PLAYBOOK).as_posix())
def test_instructions_give_a_reason_instead_of_shouting(path: Path) -> None:
    shouted = re.findall(r"\b(?:NEVER|STOP|MUST|ALWAYS|D[Oo] NOT|do NOT)\b", path.read_text(encoding="utf-8"))
    assert not shouted, f"{path.name}: write a plain sentence with its reason instead of {sorted(set(shouted))}"


def test_how_to_call_the_tracker_is_written_once() -> None:
    rule = (PLAYBOOK / "rules" / "general.md").read_text(encoding="utf-8")
    assert "Claude Code refuses a quoted text" in rule
    for role in ROLES:
        text = (AGENTS / f"{role}.md").read_text(encoding="utf-8")
        assert "Claude Code refuses a quoted text" not in text
        if role in {"product-manager", "software-engineer", "tester", "technical-writer"}:
            assert ".claude/rules/general.md" in text


def test_the_retired_key_is_gone() -> None:
    for path in [*PROMPTS, *(PLAYBOOK / "templates").rglob("*.template"), PLAYBOOK / "scripts" / "init-project.sh"]:
        assert "agent_variant" not in path.read_text(encoding="utf-8"), path
