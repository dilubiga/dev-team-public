"""PermissionRequest (Bash) hook: let an agent publish its report on the issue.

Claude Code asks before some commands that an allow rule already covers, such as a
long heredoc with lines starting with ``#``. In ``claude -p`` nobody can answer, so
the report is refused. The settings already allow ``Bash(tracker_*)``: this hook
answers yes for the same verbs, only when the whole command is one call that
publishes text, with nothing the shell would expand or run.

It says nothing about any other command: the normal prompt, or refusal, follows.
Deny rules and the PreToolUse guards still apply.
"""

from __future__ import annotations

import json
import re
import sys

from _hooklib import project_dir, read_payload, team_project

VERB = r"tracker_(?:comment_issue|create_issue|block_issue|capture_backlog_item)"
# The body stops at the first line equal to the tag, as in bash. The quotes around the tag turn expansion off.
HEREDOC = r"\"\$\(cat <<'(?P<tag>[A-Z_]+)'\n(?:(?!(?P=tag)\n).*\n)*(?P=tag)\n\)\""
# Never a leading "#": it would comment out the rest of the line, and the heredoc's body would run.
LITERAL = r"[A-Za-z0-9_.,:/-][A-Za-z0-9_.,:/#-]*|'[^']*'|\"[^\"$`\\]*\""
GAP = r"(?:[ \t]|\\\n)+"
OPTION = r"--(?!body-file\b)[a-z][a-z-]*"  # a file's content cannot be judged from the command
COMMAND = re.compile(rf"{VERB}(?:{GAP}{OPTION}{GAP}(?:{HEREDOC}|{LITERAL}))+\s*")


def publishes_only(command: str) -> bool:
    """True if `command` is one tracker call that publishes literal text, and nothing else."""
    return COMMAND.fullmatch(command) is not None


def main() -> int:
    payload = read_payload()
    command = (payload.get("tool_input") or {}).get("command")
    if (payload.get("tool_name") == "Bash" and isinstance(command, str) and publishes_only(command)
            and team_project(project_dir(payload))):
        json.dump({"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "allow"}}},
                  sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
