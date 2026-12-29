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
