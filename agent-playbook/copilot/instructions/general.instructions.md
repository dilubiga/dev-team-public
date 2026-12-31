---
applyTo: '**'
---

# General Rules (every session)

## Toolchain: `env.sh` (REQUIRED)

`env.sh`, from the dev-team plugin or copied to `.claude/env.sh`, resolves the Python toolchain the same way on every host (notably Git Bash on Windows, where `pytest` and `ruff` are often not on PATH) and defines the `tracker_*` verbs.

- **Claude Code**: a SessionStart hook loads it into every Bash command. Call the functions plainly. Never write `source .claude/env.sh && …`: Claude Code can't approve that form from an allow rule. If a function is `command not found`, run `source .claude/env.sh` once on its own and retry; if it is still missing, report BLOCKED.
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

Read and change issues with the `tracker_*` verbs (loaded like the toolchain), not with `gh` or `az`: a verb changes the state, the role and the board column together, and a direct call leaves them in disagreement. The same verbs work in file, GitHub and Azure modes, so you never need to know which one is active. In file mode, "comment on the issue" adds the text to the task's file in `tracker/`.

These are all the verbs. Don't look for others with `type`, `declare -F` or `grep`:

| Verb | Options |
|---|---|
| `tracker_list_issues` | `--state`, `--role`, `--priority`, `--search`, `--count` |
| `tracker_view_issue`, `tracker_view_issue_comments` | `--id`. The first gives title, state, role and body; the second adds every comment |
| `tracker_comment_issue` | `--id --body` |
| `tracker_transition` | `--id --from-state --to-state`, then `--from-role`, `--to-role`, `--qa-cycle` |
| `tracker_set_qa_cycle` | `--id --cycle` |
| `tracker_block_issue`, `tracker_close_issue` | `--id`, then `--comment` |
| `tracker_unblock_issue` | `--id`, then `--to-role` |
| `tracker_create_issue` | `--title --body --type --priority --role --state` |
| `tracker_capture_backlog_item` | `--title --body`, then `--parent-id` |
| `tracker_promote_backlog_item` | `--id --priority` |

A verb that fails prints its error: no `; echo "exit=$?"` after it.

Post a comment in exactly this form, as a Bash command of its own (no variable, no `echo`, nothing before or after):

```bash
tracker_comment_issue --id 7 --body "$(cat <<'EOF'
## Title
Text.
EOF
)"
```

Claude Code refuses a quoted text with a line starting with `#`, and one refused command marks your whole run as blocked. Nothing is expanded inside the heredoc: paste values, not `$(…)`.

## Changing files

Change a file with the Edit tool, create one with Write. Never write a script (`run_py -c`, `python - <<EOF`, `sed -i`, a file in `$TMPDIR`) to do it: Claude Code refuses it in unattended runs, and the write guards can't tell what it changes. For the same edit in many places, use Edit with `replace_all`.

## MCP servers

Prefer the `tracker_*` verbs and local CLIs to an MCP server. In headless runs, always pass `--strict-mcp-config`: `claude -p` starts the servers of a project's `.mcp.json` without asking.

## Asking for Clarification

When a spec, task, or requirement is ambiguous:

1. **Stop immediately** — do not guess or proceed with an assumption.
2. Write your question(s) clearly and concisely in the task file (append under `## Agent Questions`) OR
   ask the user directly if in an interactive session.
3. Wait for an answer before continuing.

**It is always better to ask one focused question than to implement the wrong thing.**
