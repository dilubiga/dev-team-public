---
applyTo: '**'
---

# General Rules (every session)

## Toolchain: `.claude/env.sh` (REQUIRED)

Every project bootstrapped from the agent-playbook has a `.claude/env.sh` that resolves the Python toolchain uniformly across hosts (notably Git Bash on Windows, where `pytest` and `ruff` are often not on PATH but `py` is). **Any agent or skill that runs tests, linters, or `pip` must source it first:**

```bash
source .claude/env.sh
```

After sourcing, use these environment variables in every command — never the bare binary name:

| Variable  | Use for                           |
|-----------|-----------------------------------|
| `${PY}`   | Any direct Python invocation      |
| `${PYTEST}` | Running tests                   |
| `${RUFF}` | Lint checks and autofix           |
| `${BLACK}` | Formatting                       |
| `${ISORT}` | Import sorting                   |
| `${PIP}`  | Installing dependencies           |

Example:
```bash
${PYTEST} --tb=short -v
${RUFF} check .
${BLACK} --check .
```

The env file also exposes a `check_toolchain` function that returns non-zero if any of pytest/ruff/black/isort is not importable by `${PY}`. The `/execute` orchestrator calls this in pre-flight and hard-fails the pipeline if anything is missing — so if you are an agent being spawned by `/execute`, you can trust that the toolchain works.

**If `source .claude/env.sh` fails, or if a command like `${PYTEST} --version` fails inside your agent session, do not fall back to static review or manual verification. Emit a BLOCKED message and halt** — fixing the environment is on-call's job, not the SWE's or the QA tester's.

## Tracker

Issue / task state goes through the `tracker_*` verbs (loaded by `.claude/env.sh`), never through `gh` or `az` directly. The same verbs work in file, GitHub and Azure modes.

## Asking for Clarification

When a spec, task, or requirement is ambiguous:

1. **Stop immediately** — do not guess or proceed with an assumption.
2. Write your question(s) clearly and concisely in the task file (append under `## Agent Questions`) OR
   ask the user directly if in an interactive session.
3. Wait for an answer before continuing.

**It is always better to ask one focused question than to implement the wrong thing.**
