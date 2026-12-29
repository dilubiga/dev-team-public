"""SessionStart hook: load env.sh into every Bash command of the session.

Claude Code runs the file named by CLAUDE_ENV_FILE before each Bash command
(subagents included), so ``tracker_*`` and ``run_pytest`` / ``run_ruff`` / ... are
simply there. Without it, agents must write ``source .claude/env.sh && tracker_x``,
which Claude Code refuses to approve from an allow rule ("'source' can run other
commands"): a prompt each time, and a plain refusal in ``claude -p``.

From the dev-team plugin, env.sh is the plugin's own, told where the plugin and the
project are; a project without ``.claude/project.env`` is not set up, and left alone.

Output of env.sh is silenced here because it would repeat on every command; run
``source .claude/env.sh`` on its own to see its warnings.
"""

from __future__ import annotations

import json
import os
import shlex
import sys
from pathlib import Path

from _hooklib import PLUGIN_ROOT, project_dir, read_payload, team_project

OLD_COPIES = ("env.sh", "hooks/_hooklib.py", "scripts/run_headless.py", "agents/tester.md")
OLD_COPIES_WARNING = ("[dev-team] this project still has its own copies of the team in .claude/, next to the plugin: "
                      "hooks run twice and an old agent can win. Run scripts/migrate_to_plugin.py from a clone of the "
                      "playbook.")


def main() -> int:
    """Append the source line once. Never blocks a session."""
    root = project_dir(read_payload())
    env_sh, exports = root / ".claude" / "env.sh", ""
    if PLUGIN_ROOT:
        if not team_project(root):
            return 0
        if any((root / ".claude" / old).exists() for old in OLD_COPIES):
            json.dump({"systemMessage": OLD_COPIES_WARNING}, sys.stdout)
        env_sh = PLUGIN_ROOT / "templates" / "env.sh.template"
        exports = (f"export DEV_TEAM_ROOT={shlex.quote(PLUGIN_ROOT.as_posix())} "
                   f"DEV_TEAM_PROJECT={shlex.quote(root.as_posix())}\n")
    target = os.environ.get("CLAUDE_ENV_FILE")
    if not target or not env_sh.is_file():
        return 0
    line = f"{exports}source {shlex.quote(env_sh.as_posix())} >/dev/null 2>&1\n"
    env_file = Path(target)
    if env_file.is_file() and line in env_file.read_text(encoding="utf-8"):
        return 0
    with env_file.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
