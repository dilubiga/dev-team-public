---
applyTo: '**'
---

# General Rules (every session)

## Toolchain: `env.sh` (REQUIRED)

`env.sh`, from the dev-team plugin or copied to `.claude/env.sh`, resolves the Python toolchain the same way on every host (notably Git Bash on Windows, where `pytest` and `ruff` are often not on PATH) and defines the `tracker_*` verbs.

- **Claude Code**: a SessionStart hook loads it into every Bash command. Call the functions plainly. Never write `source .claude/env.sh && …`: Claude Code can't approve that form from an allow rule.
- **Copilot or your own terminal** (projects with the copied file): run `source .claude/env.sh` once per shell first.

Use these functions, never the bare binary name:

| Function | Use for |
|---|---|
| `run_pytest` | Running tests: `run_pytest --tb=short -v` |
| `run_ruff` | Lint checks and autofix: `run_ruff check .` |
| `run_black` / `run_isort` | Formatting, import sorting: `run_black --check .` |
| `run_mypy` | Type checks, when the project configures mypy |
| `run_py` | Any direct Python invocation |
| `dev_team` | The team's own scripts, by name: `dev_team verify.py --lint` |
| `check_toolchain` | Non-zero if pytest, ruff, black or isort is missing |

(`${PY}`, `${PYTEST}`, `${RUFF}`, `${BLACK}`, `${ISORT}`, `${MYPY}` and `${PIP}` still exist for shell scripts.)

`/execute` runs `team_preflight` first and stops the pipeline if anything is missing, so an agent spawned by `/execute` can trust that the toolchain works.

**If `source .claude/env.sh` fails, or if a command like `run_pytest --version` fails inside your agent session, do not fall back to static review or manual verification. Emit a BLOCKED message and halt** — fixing the environment is on-call's job, not the SWE's or the QA tester's.

## Tracker

Issue / task state goes through the `tracker_*` verbs (loaded by `.claude/env.sh`), never through `gh` or `az` directly. The same verbs work in file, GitHub and Azure modes.

## MCP servers

Prefer the `tracker_*` verbs and local CLIs to an MCP server. In headless runs, always pass `--strict-mcp-config`: `claude -p` starts the servers of a project's `.mcp.json` without asking.

## Asking for Clarification

When a spec, task, or requirement is ambiguous:

1. **Stop immediately** — do not guess or proceed with an assumption.
2. Write your question(s) clearly and concisely in the task file (append under `## Agent Questions`) OR
   ask the user directly if in an interactive session.
3. Wait for an answer before continuing.

**It is always better to ask one focused question than to implement the wrong thing.**
