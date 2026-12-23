"""PreToolUse hook (Write|Edit): confine an agent's file writes to allowed globs.

Wired per role in the agent frontmatter by scripts/build-prompts.sh, e.g. the
tester may write test files but never source code:

    python "${CLAUDE_PROJECT_DIR}/.claude/hooks/guard_write_scope.py" \\
        --allow 'tests/**' --allow '**/test_*.py' || exit 2

A path outside the project, or inside it but matching no --allow glob, is
refused with exit 2 and a reason on stderr (Claude sees the reason). A deny
from a frontmatter hook is honoured; only an *allow* from one is ignored.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from _hooklib import glob_to_regex, project_dir, read_payload, relative_to_project

PATH_KEYS = ("file_path", "notebook_path", "path")


def target_path(tool_input: dict) -> str | None:
    """The file a Write/Edit/NotebookEdit call would change."""
    for key in PATH_KEYS:
        value = tool_input.get(key)
        if isinstance(value, str) and value:
            return value
    return None


def check_path(path: str, root: Path, cwd: Path, allowed: list[str]) -> str | None:
    """Return a refusal reason, or None if `path` matches an allowed glob."""
    rel = relative_to_project(path, root, cwd)
    if rel is None:
        return f"`{path}` is outside the project; this role may only write {', '.join(allowed)}."
    if any(glob_to_regex(glob).match(rel) for glob in allowed):
        return None
    return f"`{rel}` is outside this role's write scope ({', '.join(allowed)}). Report what needs changing instead."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--allow", action="append", required=True, help="glob relative to the project root")
    args = parser.parse_args(argv)

    payload = read_payload()
    path = target_path(payload.get("tool_input") or {})
    if path is None:
        return 0
    root = project_dir(payload)
    cwd = Path(payload.get("cwd") or root)
    reason = check_path(path, root, cwd, args.allow)
    if reason is None:
        return 0
    print(f"[guard:write-scope] Blocked: {reason}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
