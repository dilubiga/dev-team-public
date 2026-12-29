"""PreToolUse hook (Write|Edit|NotebookEdit): confine each team role's file writes.

Registered once in .claude/settings.json. The role comes from the payload's
``agent_type``; any other session or agent is left alone. The scopes are read
from `.claude/write-scopes.json`, so a project adapts them without touching
this file. Each role has:

    allow  globs it may write (absent = everything, empty = nothing)
    deny   globs it may never write, even when `allow` matches

A role missing from the file, or a missing file, uses DEFAULT_SCOPES. An
unreadable file blocks the team's writes: a broken limit must not mean no limit.
guard_bash.py applies the same scopes to `>`, `sed -i`, `mv`, `rm`, `cp`...

A refusal is exit 2 with a reason on stderr (Claude sees the reason).
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from _hooklib import (
    glob_to_regex,
    in_another_checkout,
    in_plugin,
    project_dir,
    read_payload,
    relative_to_project,
    static_prefix,
    team_role,
)

PATH_KEYS = ("file_path", "notebook_path", "path")
SCOPES_FILE = ".claude/write-scopes.json"

# Same content as templates/write-scopes.json.template (a test compares them).
DEFAULT_SCOPES: dict[str, dict[str, list[str]]] = {
    "product-manager": {"allow": []},
    "qa-reviewer": {"allow": []},
    "refactoring-reviewer": {"allow": []},
    "tester": {"allow": ["tests/**", "**/test_*.py", "**/*_test.py", "**/conftest.py"]},
    "technical-writer": {
        "allow": ["_docs/**"],
        "deny": ["_docs/PROCESS.md", "_docs/*TRACKER-GUIDE.md"],
    },
    # What judges the SWE's work: test, lint, type and coverage settings.
    "software-engineer": {
        "deny": [
            "**/pyproject.toml", "**/setup.cfg", "**/tox.ini", "**/pytest.ini", "**/.pytest.ini", "**/ruff.toml",
            "**/.ruff.toml", "**/mypy.ini", "**/.mypy.ini", "**/.flake8", "**/.pylintrc", "**/.coveragerc",
            "**/pyrightconfig.json", ".pre-commit-config.yaml", "**/.eslintrc*", "**/eslint.config.*",
            "**/jest.config.*", "**/vitest.config.*", "tests/acceptance/**",
        ],
    },
    "oncall-engineer": {
        "allow": [
            ".gitignore", ".gitattributes", ".dockerignore", ".editorconfig", ".pre-commit-config.yaml",
            ".github/**", ".gitlab-ci.yml", "azure-pipelines*.yml", ".azure-pipelines/**",
            "Makefile", "Dockerfile*", "docker-compose*.yml", "compose*.yml",
            "**/pyproject.toml", "**/setup.cfg", "**/tox.ini", "**/pytest.ini", "**/ruff.toml", "**/.ruff.toml",
            "**/mypy.ini", "**/.flake8", "**/.coveragerc", "**/pyrightconfig.json",
            "**/requirements*.txt", "**/requirements*.in", "**/constraints*.txt", "requirements/**",
            "**/environment*.yml", "**/uv.lock", "**/poetry.lock", "**/Pipfile", "**/Pipfile.lock",
            "**/package.json", "**/package-lock.json", "**/pnpm-lock.yaml", "**/yarn.lock",
            ".claude/project.env", "tracker/**",
        ],
        "deny": ["src/**", "tests/**", ".claude/hooks/**", ".claude/settings*.json"],
    },
}


class BadScopes(ValueError):
    """.claude/write-scopes.json exists but cannot be used."""


@dataclass(frozen=True)
class Scope:
    """What one role may write. ``allow=None`` means no allow-list."""

    allow: tuple[str, ...] | None = None
    deny: tuple[str, ...] = ()

    def refusal(self, rel: str) -> str | None:
        """Why `rel` (POSIX, relative to the project) may not be written, or None."""
        names = (rel, f"{rel}/")  # a directory target: `cp x tests`, `rm -rf src`
        for glob in self.deny:
            if any(glob_to_regex(glob).match(n) for n in names) or static_prefix(glob).startswith(f"{rel}/"):
                return f"`{rel}` is outside this role's write scope (protected by `{glob}`)"
        if self.allow is None or any(glob_to_regex(g).match(n) for g in self.allow for n in names):
            return None
        return f"`{rel}` is outside this role's write scope ({', '.join(self.allow) or 'it writes no file'})"


def load_scope(root: Path, role: str) -> Scope:
    """The role's scope from the project's file, else the default one.

    Raises:
        BadScopes: If the file is not valid JSON of the expected shape.
    """
    path = root / SCOPES_FILE
    raw: object = {}
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise BadScopes(f"{SCOPES_FILE} is unreadable ({exc})") from exc
    if not isinstance(raw, dict):
        raise BadScopes(f"{SCOPES_FILE} must be a JSON object")
    entry = raw.get(role, DEFAULT_SCOPES.get(role, {}))
    if not isinstance(entry, dict) or not set(entry) <= {"allow", "deny"} or not all(
        isinstance(v, list) and all(isinstance(g, str) for g in v) for v in entry.values()
    ):
        raise BadScopes(f"{SCOPES_FILE}: `{role}` takes only `allow` and `deny`, each a list of globs")
    return Scope(tuple(entry["allow"]) if "allow" in entry else None, tuple(entry.get("deny", ())))


def target_path(tool_input: dict) -> str | None:
    """The file a Write/Edit/NotebookEdit call would change."""
    for key in PATH_KEYS:
        value = tool_input.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def check_path(path: str, root: Path, cwd: Path, scope: Scope) -> str | None:
    """Return a refusal reason, or None if the role may write `path`."""
    if in_plugin(path, root, cwd):
        return f"`{path}` belongs to the dev-team plugin itself"
    rel = relative_to_project(path, root, cwd)
    if rel is None:
        if in_another_checkout(path, root, cwd):
            return f"`{path}` belongs to another checkout: this task's files are under {root.as_posix()}"
        if scope.allow is None:
            return None  # deny-list role: permission rules decide outside the project
        return f"`{path}` is outside the project; this role may only write {', '.join(scope.allow) or 'nothing'}"
    return scope.refusal(rel)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--allow", action="append", help="fixed globs (agent files generated before 2026-12-28)")
    args = parser.parse_args(argv)

    payload = read_payload()
    role = team_role(payload)
    path = target_path(payload.get("tool_input") or {})
    if path is None or (role is None and not args.allow):
        return 0
    root = project_dir(payload)
    try:
        scope = Scope(tuple(args.allow)) if args.allow else load_scope(root, role or "")
        reason = check_path(path, root, Path(payload.get("cwd") or root), scope)
    except BadScopes as exc:
        reason = f"{exc}; a human must fix it"
    if reason is None:
        return 0
    print(f"[guard:write-scope] Blocked: {reason}. Report what needs changing instead.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
