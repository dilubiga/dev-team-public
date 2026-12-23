---
applyTo: '**'
---

# Supply chain

Self-propagating package worms (Shai-Hulud and its variants) run when a dependency is installed, steal the tokens they find, publish themselves with them, and hide where code re-runs on its own. These rules are enforced by hooks in Claude Code; under Copilot they are the only barrier, so follow them literally.

- Never install, update or fetch-and-run a package (`npm install`, `npm ci`, `npx`, `pip install`, `uv add`, `uvx`, `yarn`, `bun add`, …). Report the dependency you need, with the exact version; a human or the on-call engineer adds it, pinned in the lockfile, and only once the version is at least 7 days old.
- Never publish a package or touch registry credentials (`npm publish`, `npm token`, `npm login`, `twine upload`, `uv publish`, …).
- Never pipe a download into an interpreter (`curl … | sh`, `irm … | iex`).
- Never edit agent, CI or editor configuration: `.claude/settings*.json`, `.claude/hooks/`, `.claude/agents/`, `.claude/skills/`, `.claude/commands/`, `.claude/rules/`, `.mcp.json`, `CLAUDE.md`, `.github/workflows/`, `.github/instructions/`, `.vscode/tasks.json`, `.vscode/settings.json`, `.npmrc`. Describe the change in your report instead.
- If you see a file named `setup_bun.js`, `bun_environment.js` or `truffleSecrets.json`, a workflow mentioning Shai-Hulud, or an install script that downloads code: stop, do not run anything in the project, and report it as a security incident.
