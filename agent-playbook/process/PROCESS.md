# Development Pipeline — Process Document

This is the **single source of truth** for how the agent team operates.
Every agent and every orchestrator session must follow this document without exception.
If this document conflicts with an agent's instructions, this document wins.

---

## Table of Contents

1. [Pipeline Overview](#1-pipeline-overview)
2. [Task Lifecycle](#2-task-lifecycle)
3. [Role Boundaries](#3-role-boundaries)
4. [Orchestrator Rules](#4-orchestrator-rules)
5. [Rejection & Rework Flow](#5-rejection--rework-flow)
6. [Commit Convention](#6-commit-convention)
7. [Refactoring Workflow](#7-refactoring-workflow)
8. [Discovery Issues](#8-discovery-issues)
9. [Repo Initialisation (One-Time Setup)](#9-repo-initialisation-one-time-setup)
10. [Issue-Tracker Pipeline](#10-issue-tracker-pipeline-when-tracker-github-issues-or-tracker-azure-boards)
11. [CI/CD Failure Flow](#11-cicd-failure-flow)

---

## 1. Pipeline Overview

```
  ┌────────────────────────────────────────────────────────────────────┐
  │                        IDEATOR (Human)                             │
  │  Creates tasks            │  Answers agent questions  │ Approves push│
  └──────────────┬────────────────────────────────────────────────────┘
                 │
                 ▼
  ┌──────────────────────────┐
  │   PM — Grooming (Job 1)  │  Researches codebase, writes spec
  │   needs-grooming         │──► ready-for-dev
  │   [asks if ambiguous]    │    (or BLOCKED waiting for human)
  └──────────────┬───────────┘
                 │
                 ▼
  ┌──────────────────────────┐
  │   QA — Acceptance tests  │  Writes tests/acceptance/ from the spec,
  │   (before any code)      │  the human approves them, SWE cannot edit
  └──────────────┬───────────┘
                 │
                 ▼
  ┌──────────────────────────┐
  │   SWE — Implementation   │  Reads spec, writes tests first (TDD),
  │   ready-for-dev          │  implements, runs suite
  │   [asks if unclear]      │──► in-progress, then ready-for-qa + report
  └──────────────┬───────────┘
                 │
                 ▼
  ┌──────────────────────────┐       ┌─────────────────────────────┐
  │   QA — Verification      │ FAIL  │  SWE reworks                │
  │   ready-for-qa           │──────►│  (max 3 cycles total)       │
  │                          │       │  cycle 3 fail → human gate  │
  └──────────────┬───────────┘       └─────────────────────────────┘
                 │ PASS
                 ▼
  ┌──────────────────────────┐       ┌─────────────────────────────┐
  │   PM — Acceptance (Job 2)│REJECT │  SWE reworks with PM notes  │
  │   ready-for-acceptance   │──────►│  may need re-grooming       │
  │                          │       └─────────────────────────────┘
  └──────────────┬───────────┘
                 │ ACCEPT
                 ▼
  ┌──────────────────────────┐
  │   TechWriter — Docs      │  In every tracker mode: writes the doc in
  │   ready-for-docs         │  _docs/, or says why none is needed
  │                          │──► DOCS DONE
  └──────────────┬───────────┘
                 │ DOCS DONE
                 ▼
  ┌──────────────────────────┐
  │   IDEATOR reviews diff   │  Human approves git push
  │   Orchestrator commits   │──► done
  └──────────────────────────┘
```

---

## 2. Task Lifecycle

A task goes through the same states whatever the tracker. `tracker_transition` changes the state in all three modes; nobody renames files or edits labels by hand.

| State | Meaning | File mode | GitHub mode (label) | Azure mode (tag, `System.State`) |
|---|---|---|---|---|
| `needs-grooming` | Raw task, waiting for the PM | `NNN-desc.todo.md` | `needs-grooming` | `needs-grooming`, New |
| `ready-for-dev` | Spec written, waiting for the SWE | `NNN-desc.groomed.md` | `ready-for-dev` | `ready-for-dev`, Active |
| `in-progress` | SWE at work | `NNN-desc.in-progress.md` | `in-progress` | `in-progress`, Active |
| `ready-for-qa`, `rework-needed` | Waiting for QA, or back to the SWE | same file, marker on its last line | same name | same name, Active |
| `ready-for-acceptance`, `ready-for-docs` | Waiting for the PM, then the technical-writer | same file, marker on its last line | same name | same name, Resolved |
| `blocked` | Waiting for an answer | marker in the file | `blocked` | `blocked`, New |
| `backlog` | Dormant idea, until a human promotes it | `NNN-desc.backlog.md` | `backlog` | `backlog`, New |
| `done` | Accepted, documented, committed | `done/NNN-desc.md` | closed issue | Closed |

### File names (file mode)
```
NNN-short-description.STATE.md
```
- `NNN` — zero-padded 3-digit sequence number (001, 002, ..., 099, 100)
- `short-description` — lowercase, hyphens, max 40 chars
- `STATE` — one of: `todo`, `groomed`, `in-progress`, `backlog`
- Files in `done/` and `rejected/` drop the state suffix

**Examples:**
```
tracker/001-add-black-scholes-pricer.todo.md
tracker/001-add-black-scholes-pricer.groomed.md
tracker/001-add-black-scholes-pricer.in-progress.md
tracker/done/001-add-black-scholes-pricer.md
```

---

## 3. Role Boundaries

They hold for every task: each role checks the one before it, and a role that does two jobs checks nothing.

| Role | Can do | Cannot do |
|---|---|---|
| **Ideator (human)** | Everything | — |
| **PM** | Read code, write specs and create tasks through `tracker_*`, read reports | Write files, run tests, commit |
| **SWE** | Read/write code, run tests locally, move its task forward | Decide completeness, commit, push |
| **QA** | Read code, run tests, write reports | Fix code, accept/reject task, commit |
| **Technical Writer** | Read code, write docs in `_docs/`, post documentation reports | Modify code or tests, accept tasks, commit |
| **On-Call** | Fix configuration, CI and dependencies; commit; push after a human agrees | Change source, tests, hooks or settings; accept tasks |
| **Refactoring Reviewer** | Read code, return a review report | Write any file, run commands, create tasks (the PM does) |
| **Orchestrator** | Spawn agents, move tasks, commit (after PM accept + tech writer + human approval) | Skip steps, accept tasks, write code |

### The Five Iron Rules
1. **The PM writes no code**, not even a one-liner "to illustrate": it would decide the implementation
2. **The SWE does not decide whether a task is complete**: QA and the PM do
3. **QA does not fix code**: whoever fixes it can no longer judge it
4. **On-Call does not change feature logic**: infrastructure only; feature bugs go to QA
5. **The orchestrator skips neither PM grooming nor QA**, for any task

---

## 4. Orchestrator Rules

The orchestrator is the main Claude Code session that coordinates the agents. It follows these rules:

### Batch Processing
- Default batch size: **2 tasks** (configurable per project in `CLAUDE.md` under `batch_size`)
- Pick the next `N` tasks with `tracker_list_issues --state <state>`, in the three modes alike. States in this order, to finish what is started before opening something new: `rework-needed`, `in-progress`, `ready-for-qa`, `ready-for-acceptance`, `ready-for-docs`, `ready-for-dev`, `needs-grooming`
- Within a state: priority (high, medium, low), then number. The verb already sorts them
- `blocked` and `backlog` tasks are never picked: a human answers the first and promotes the second
- Process tasks in a batch before starting the next batch
- If a task becomes **blocked** on the way, carry on with the others
- One task at a time by default. With `max_parallel` above 1 in `CLAUDE.md`, tasks run at once, each in its own worktree and branch; one agent per checkout, never more than `max_parallel` agents
- One `/execute` spends at most `execute_budget_usd` (`CLAUDE.md`). A human opens each budget
- **Refactoring tasks** that the PM created from a refactoring review are processed identically to any other task — PM grooms them, SWE implements, QA verifies, PM accepts. No special handling is needed.

### The Recurring Loop
After completing a batch:
1. Check whether any of these states still has a task
2. If yes: process the next batch automatically
3. If no: report "Backlog empty — all tasks complete." and stop

This loop continues without human intervention unless a gate is hit.

### Agent Invocation Syntax
The orchestrator launches each role by **name**, through the wrapper that sets its turn and dollar limits:

```bash
# PM grooming
dev_team run_headless.py --agent product-manager \
  "Groom task #NNN"

# SWE implementation
dev_team run_headless.py --agent software-engineer \
  "Implement task #NNN"

# QA verification
dev_team run_headless.py --agent tester \
  "Verify task #NNN"

# PM acceptance
dev_team run_headless.py --agent product-manager \
  "Acceptance review for task #NNN"

# Technical Writer (after PM accept, in every tracker mode)
dev_team run_headless.py --agent technical-writer \
  "Write the documentation for task #NNN"

# On-Call (as needed)
dev_team run_headless.py --agent oncall-engineer \
  "Diagnose failure: [paste error summary]"

# Refactoring review (manual, not part of main loop)
dev_team run_headless.py --agent refactoring-reviewer \
  "Review module src/pricing/"
# Save its answer as tracker/refactor-review-<date>.md; the human picks tasks; the PM creates them:
dev_team run_headless.py --agent product-manager \
  "Create refactoring tasks REFACTOR-01 from tracker/refactor-review-<date>.md"
```

To talk to a role yourself, in a session you can answer: `claude --agent <role>`. A path (`.claude/agents/<role>.md`) is refused by Claude Code.

### Commit Protocol
After PM acceptance and **human approval of the diff**:
```bash
git add <files changed by this task only>
git commit -m "[TASK-NNN] brief description of what was implemented"
```
- One commit per task (squash if SWE made multiple commits)
- Commit message must reference the task number
- **Never `git push` without explicit human instruction**

### Handling Failure Cycles
```
QA FAIL cycle 1 → return task to SWE, append QA report
QA FAIL cycle 2 → return task to SWE, append QA report (second)
QA FAIL cycle 3 → stop, escalate to human: "Task NNN has failed QA 3 times. Human review needed."
3 returns in all (QA FAIL + PM REJECTED), or 2 failed runs in a row of one role → the breaker stops the task; the others carry on

QA FAIL needs proof (failing test or command output). Style, older problems and anything unproven are observations: they never send a task back.
SWE or QA blocked by a question → the PM answers from the spec, the docs or the code; the human is asked only what is left

PM REJECT → return task to SWE with rejection notes
            If PM rejects after cycle 2 QA pass → consider re-grooming:
            ask human if the spec needs to change
```

---

## 5. Rejection & Rework Flow

### QA Fails
```
QA posts its failure report on the task
  └── Orchestrator calls SWE with: "Fix QA failures of task #NNN"
      SWE reads QA report, fixes issues, re-runs tests, updates implementation report
      └── Orchestrator calls QA again
          └── if PASS: proceed to PM acceptance
              if FAIL: repeat (max 3 total cycles)
                       if cycle 3 FAIL: escalate to human
```

### PM Rejects
```
PM posts its rejection notes on the task
  └── Orchestrator calls SWE with: "Rework task #NNN based on the PM rejection"
      SWE reads rejection reasons, implements changes
      └── Orchestrator calls QA again (counts as a new cycle)
          └── Proceed normally through QA → PM
              If PM rejects again after QA pass:
              Orchestrator asks human: "PM has rejected twice. Do you want to re-groom the spec?"
```

### Block / Unblock contract

When an agent is blocked by ambiguity it calls `tracker_block_issue --id N --comment "..."`. The dispatcher sets the state to `blocked` and the role to `human`, and records the role that was active before the block (a hidden comment in the file and GitHub modes, a `previous-role-*` tag in Azure mode). A blocked task leaves its queue: `tracker_list_issues --state ready-for-dev` no longer shows it, `--state blocked` does.

When the human answers and the orchestrator (or a future agent) calls `tracker_unblock_issue --id N`, the dispatcher restores the previous **role** — but it does **not** restore the previous state. The work item is left in an in-between condition until the caller issues a follow-up `tracker_transition --id N --to-state <next>`.

**Rule:** every `tracker_unblock_issue` call must be immediately followed by a `tracker_transition --to-state` so the work item lands on a real pipeline state. The orchestrator and any agent that performs unblocks must follow this two-call sequence; otherwise the kanban / queue shows a work item with `role-<X>` but no state tag, and `/execute`'s state-based scan will skip it.

This contract holds across all three backends. The file backend is slightly more forgiving (it preserves the on-disk state suffix through block/unblock) but the rule is the same: callers must transition explicitly.

---

## 6. Commit Convention

```
[TASK-NNN] brief description in imperative mood
```

**Examples:**
```
[TASK-001] add Black-Scholes pricer with Greeks
[TASK-007] fix null handling in ETL pipeline
[TASK-023] refactor auth middleware to inject token store
```

**Rules:**
- Imperative mood ("add", "fix", "refactor" — not "added", "fixes")
- Brief: max 72 characters total including the prefix
- Each task = one commit; squash if SWE made intermediate commits
- Reference the task number so the commit links to the tracker file

---

## 7. Refactoring Workflow

The refactoring workflow is a **separate entry point** from the main pipeline.

```
Ideator specifies scope
      │
      ▼
Refactoring Reviewer reads code → produces review report + proposed tasks
      │
      ▼
Ideator reviews report, selects which tasks to action
      │
      ▼
The PM creates the selected tasks (`needs-grooming`)
      │
      ▼
Normal pipeline: PM groom → SWE implement → QA verify → PM accept → commit
```

Refactoring tasks flow through the full pipeline like any other task.
The PM will groom them (possibly abbreviated, since the reviewer's report is already detailed).
QA will verify that the refactor preserved behavior (existing tests must still pass).

---

## 8. Discovery Issues

During implementation or QA verification, agents may discover problems **outside the scope of the
current task** — a bug in adjacent code, tech debt, a missing edge case, a security concern, etc.

### Rule: Never Fix Inline

Discovery issues are **never fixed inline**. The discovering agent creates a new backlog item and
continues with their current task. The discovery item enters the normal pipeline: the PM will groom it,
prioritize it, and assign it to the SWE when the time comes.

### Who Can Create Discovery Issues

| Agent | When | What they create |
|---|---|---|
| **SWE** | During implementation — finding bugs, tech debt, or edge cases in adjacent code | Backlog task (file or issue) |
| **QA** | During testing — finding test gaps, security concerns, or bugs outside current scope | Backlog task (file or issue) |
| **Refactoring Reviewer** | During code review — each proposed refactoring becomes a task | Backlog tasks (file or issue) |

**The PM and On-Call create no discovery issues**: PM creates tasks via grooming; On-Call creates tasks
only for infrastructure incidents.

> **Exception — PM backlog capture during grooming.** During Job 1 (task grooming), the PM iterates over
> the `Out of Scope` bullets of the spec it just wrote and captures each concrete, actionable one as a
> **dormant** backlog issue (`backlog` + `role-human`, NOT `needs-grooming`). This is not a
> discovery issue in the SWE/QA sense — it does not enter the active pipeline and is invisible to the
> orchestrator until a human promotes it. See `agents/product-manager.md` Step 4.5 for the
> qualification rules (strict: verb + object, no vague aspirations) and `process/GITHUB-TRACKER-GUIDE.md`
> for the label transitions.

### How to Create One

The same command in the three modes:

```bash
tracker_create_issue --title "[DISCOVERY] Brief description" --body "..." \
  --type bugfix --priority medium --role pm --state needs-grooming
```

- Always `needs-grooming` and `pm`: the PM grooms it before anyone acts on it
- `bugfix` for bugs, `refactor` for tech debt, `feature` for missing functionality
- `high` for security or data-loss risks, `medium` otherwise
- The body names the task you were working on and the evidence: file and line, test name, or command

### Constraints

1. **Never self-assign** — the discovering agent must not pick up their own discovery issue
2. **Never expand current task scope** — the discovery is a separate backlog item
3. **Always include evidence** — file, line, test, or command that revealed the issue
4. **Always reference the originating task** — so the PM has context when grooming
5. **Log it in your report** — SWE logs in Implementation Report, QA logs in QA Report, Reviewer logs in Review Report

---

## 9. Repo Initialisation (One-Time Setup)

This step runs **once per project**, before the main pipeline starts. It is not part of the recurring
PM→SWE→QA loop.

```
Ideator confirms: visibility, branch strategy, protection rules
      │
      ▼
On-Call — Job 2
  1. git init -b main
  2. Create .gitignore (if absent)
  3. Initial commit (staged files only — never git add .)
  ── tracker: file → stop here (local repo only; no remote, no board, no labels) ──
  4. Create / link the remote (gh repo create for GitHub; existing Azure Repos repo for Azure)
  5. Create GitHub Project board (github-issues, if requested) → links to repo, updates CLAUDE.md
  6. Create develop branch (if requested)
  7. Apply branch protection rules to main (if requested)
  8. Seed tracker labels / tags (github-issues or azure-boards)
      │
      ▼
Ideator reviews the repo (locally, or on GitHub / Azure), confirms setup
      │
      ▼
Normal pipeline begins (PM groom → SWE → QA → PM accept → commit → push)
```

**Invocation:**
```bash
claude --agent oncall-engineer \
  "Initialise the repo for /path/to/project"
```

In file mode On-Call only asks about the default branch; the remaining questions apply to github / azure modes.

**On-Call will ask before proceeding:**
- Repository visibility: public or private?
- Default branch: `main` or other?
- Create `develop` branch alongside `main`?
- Apply branch protection rules to `main`?

On-Call never pushes to an existing remote without explicit human confirmation.

---

## 10. Issue-Tracker Pipeline (when `tracker: github-issues` or `tracker: azure-boards`)

When a project uses an issue-tracker backend, the pipeline logic is identical to the file-based mode,
but the transport layer changes entirely. **The pipeline semantics are the same across both
backends** — the same agents run, the same state machine applies, and the orchestrator's behaviour
is identical. Only the underlying mechanism (labels + Project fields vs. tags + `System.State`)
differs.

### State machine
- **File mode**: `*.todo.md` → `*.groomed.md` → `*.in-progress.md` → `done/` (renames)
- **Issue-tracker modes**: `needs-grooming` → `ready-for-dev` → `in-progress` → `ready-for-qa` → `ready-for-acceptance` → `ready-for-docs` → issue / work-item closed
  - In **GitHub mode** the state is the active label on the issue, plus a `docs-done` label between PM accept and close.
  - In **Azure mode** the state is the active state-tag on the work item, paired with a `System.State` value (Agile: New / Active / Resolved / Closed by default; configurable per-project via `AZ_STATE_*` env vars).
- **Dormant side state**: `backlog` + `role-human` — captured by the PM from Out-of-Scope bullets during grooming. Not part of the active pipeline; a human must promote it by swapping to `needs-grooming` + `role-pm` (via `tracker_promote_backlog_item`) before it enters the state machine above.

### Agent identity
All agents run as the **authenticated CLI user** (the ideator) — `gh` for GitHub mode, `az` for Azure mode. Agents identify themselves by signing their comments (e.g., `## Implementation Report — SWE Agent`). There are no separate accounts per agent in either backend.

### Priority
The orchestrator picks issues in priority order: `priority-high` > `priority-medium` > `priority-low`. Within the same priority, lowest ID wins. The dispatcher's `tracker_list_issues` returns items pre-sorted by priority then ID in both backends.

### Visual kanban
- **GitHub mode**: if a Project is configured, the orchestrator updates Project fields (Pipeline, Status, Priority, Agent, QA Cycle) alongside labels for a kanban view on the GitHub web UI.
  - Pipeline stages: Backlog → Development → QA → Acceptance → **Documentation** → Done (plus a side-state of Blocked)
  - Status values: Backlog → Ready → In progress → In review → **In documentation** → Done
  - Grooming is **not** a separate Pipeline value. While the PM is grooming, the issue stays in `Backlog` with `needs-grooming` + `role-pm`.
- **Azure mode**: ADO renders a kanban board automatically per Boards. Columns map to `System.State` (Agile: New / Active / Resolved / Closed). The state-tag (e.g. `ready-for-qa`) carries the fine-grained pipeline phase within a `System.State`. No custom Project-board fields are required.

### Role tags / labels
Exactly one `role-*` label / tag is active at a time, showing who currently owns the issue / work item. When an agent is blocked and needs human input, it sets the state to `blocked` and the role to `role-human` (see §5 "Block / Unblock contract").

### QA cycle tracking
QA cycle labels / tags (`qa-cycle-1`, `qa-cycle-2`, `qa-cycle-3`) are used instead of counting sections in a file. The orchestrator reads them to enforce the 3-cycle limit. Same vocabulary in both backends.

### Commit convention
Both issue-tracker modes use the same commit convention, with issue / work-item numbers in place of task file numbers:
```
[ISSUE-NNN] brief description in imperative mood
```

### Full reference
- GitHub mode: `process/GITHUB-TRACKER-GUIDE.md` — label system, transition matrix, `gh` commands, Project-board field updates.
- Azure mode: `process/AZURE-TRACKER-GUIDE.md` — tag system, transition matrix, `az boards` invocations, Comments REST API usage.

Both guides implement the same pipeline semantics described above; the differences are limited to the transport layer.

---

## 11. CI/CD Failure Flow

```
CI fails on a commit (lint, tests, build, deploy)
      │
      ▼
On-Call diagnoses root cause
      │
      ├── Infrastructure issue → On-Call fixes → verifies → reports
      │
      └── Feature code issue → On-Call escalates to QA as a QA failure
                                (creates a new task or flags existing one)
```

On-Call **never modifies feature logic** to make CI pass. If a test failure
points to a bug in the code under test, On-Call hands it back to the QA / SWE
loop instead of patching the symptom.
