"""SessionStart hook: load .claude/env.sh into every Bash command of the session.

Claude Code runs the file named by CLAUDE_ENV_FILE before each Bash command
(subagents included), so ``tracker_*`` and ``run_pytest`` / ``run_ruff`` / ... are
simply there. Without it, agents must write ``source .claude/env.sh && tracker_x``,
which Claude Code refuses to approve from an allow rule ("'source' can run other
commands"): a prompt each time, and a plain refusal in ``claude -p``.

Output of env.sh is silenced here because it would repeat on every command; run
``source .claude/env.sh`` on its own to see its warnings.
"""

from __future__ import annotations

import os
import shlex
import sys
from pathlib import Path

from _hooklib import project_dir, read_payload


def main() -> int:
    """Append the source line once. Never blocks a session."""
    root = project_dir(read_payload())
    env_sh = root / ".claude" / "env.sh"
    target = os.environ.get("CLAUDE_ENV_FILE")
    if not target or not env_sh.is_file():
        return 0
    line = f"source {shlex.quote(env_sh.as_posix())} >/dev/null 2>&1\n"
    env_file = Path(target)
    if env_file.is_file() and line in env_file.read_text(encoding="utf-8"):
        return 0
    with env_file.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
