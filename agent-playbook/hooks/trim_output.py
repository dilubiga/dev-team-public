"""PostToolUse (Bash) hook: keep huge pytest output out of the context.

The command has already run; this only changes what Claude sees. When a
pytest run prints more than TRIM_OUTPUT_MAX_LINES lines of stdout (default
150), Claude gets the last TRIM_OUTPUT_KEEP_LINES (default 100) — where the
failures and the summary are — behind a one-line note. The replacement keeps
the Bash tool's output shape, as `updatedToolOutput` requires:
{stdout, stderr, interrupted, isImage, ...}.
"""

from __future__ import annotations

import json
import os
import sys

from _hooklib import UnparseableCommand, full_stdout, program, read_payload, simple_commands


def runs_pytest(command: str) -> bool:
    """True if any simple command in `command` is pytest (`pytest …`, `python -m pytest …`)."""
    try:
        commands = list(simple_commands(command))
    except UnparseableCommand:
        return "pytest" in command
    for words in commands:
        prog = program(words[0])
        if prog in ("pytest", "py.test", "run_pytest") or ("pytest" in words[1:3] and "-m" in words[1:3]):
            return True
    return False


def main() -> int:
    payload = read_payload()
    if payload.get("tool_name") != "Bash":
        return 0
    response = payload.get("tool_response")
    command = (payload.get("tool_input") or {}).get("command") or ""
    if not isinstance(response, dict) or not isinstance(response.get("stdout"), str) or not runs_pytest(command):
        return 0

    max_lines = int(os.environ.get("TRIM_OUTPUT_MAX_LINES", "150"))
    keep = int(os.environ.get("TRIM_OUTPUT_KEEP_LINES", "100"))
    stdout = full_stdout(response)
    lines = (stdout or "").splitlines()
    if len(lines) <= max_lines:
        return 0

    hidden = len(lines) - keep
    trimmed = f"[trim_output: {hidden} earlier lines of pytest output hidden; last {keep} shown]\n"
    # With the path of the full output in the answer, Claude Code shows its first 2 KB instead of `trimmed`.
    if path := response.get("persistedOutputPath"):
        trimmed += f"[full output: {path}]\n"
        response = {k: v for k, v in response.items() if not k.startswith("persistedOutput")}
    trimmed += "\n".join(lines[-keep:])
    json.dump(
        {
            "hookSpecificOutput": {
                "hookEventName": "PostToolUse",
                "updatedToolOutput": {**response, "stdout": trimmed},
            }
        },
        sys.stdout,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
