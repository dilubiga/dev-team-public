---
name: init
description: Sets up the current project for the dev-team plugin (settings.json, project.env, CLAUDE.md, tracker/). Only when the user asks for it.
disable-model-invocation: true
argument-hint: "[quant-finance | web-app | cli-tool | data-pipeline] [--github | --azure]"
---

# Set up the project

Arguments given by the user: `$ARGUMENTS`

1. Run this once, with the user's arguments in place of `<arguments>` (default: `quant-finance`):
   ```bash
   bash "${CLAUDE_PLUGIN_ROOT}/scripts/init-project.sh" . <arguments> --plugin
   ```
   Existing files are kept.
2. Report what was created and what was skipped. If `.claude/settings.json` already existed, say that its rules were not changed and that the user must compare it with `${CLAUDE_PLUGIN_ROOT}/templates/settings.json.template`.
3. Tell the user what is left: fill in `CLAUDE.md`, fill in `.claude/project.env` for a GitHub or Azure tracker, then restart Claude Code so the new settings load.

Do not fill in or commit anything yourself.
