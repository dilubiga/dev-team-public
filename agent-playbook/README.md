# Agent Playbook — Reusable AI Development Team

> **First project?** [`docs/demarrer-un-projet.md`](../docs/demarrer-un-projet.md) (in French) goes step by step, from an empty folder to the first commit.

A portable framework for deploying a consistent AI development team on any project.
Think of it as a consulting firm's operating manual: the methodology stays the same, only the client brief changes.

---

## Table of Contents

- [What This Is](#what-this-is)
- [The Team](#the-team)
- [The Pipeline](#the-pipeline)
- [Where You (the Ideator) Must Intervene](#where-you-the-ideator-must-intervene)
- [Quick Start](#quick-start)
- [Coding Standards](#coding-standards)
- [Portability — How the Team Stays Project-Agnostic](#portability--how-the-team-stays-project-agnostic)
- [Guardrails — What the Team Can't Do](#guardrails--what-the-team-cant-do)
- [File Structure Reference](#file-structure-reference)
- [GitHub Issues Mode](#github-issues-mode)
- [Azure DevOps Boards Mode](#azure-devops-boards-mode)
- [Discovery Issues](#discovery-issues)
- [Adding New Skills](#adding-new-skills)
- [Onboarding Checklist](#onboarding-checklist)

---

## What This Is

This playbook defines a **7-agent team** that runs inside Claude Code. Each agent has a clearly bounded role. Together they run a disciplined pipeline from raw idea to committed code — with the human ideator in control at every critical gate.

The playbook is **project-agnostic**: copy it to any project, fill in one `CLAUDE.md` file, and the team knows what to do.

---

## The Team

| Agent | File | Role |
|---|---|---|
| **Product Manager** | `agents/product-manager.md` | Grooms raw tasks into precise specs; accepts or rejects completed work |
| **Software Engineer** | `agents/software-engineer.md` | Implements code and writes tests from groomed specs |
| **Tester (QA)** | `agents/tester.md` | Before the code: writes acceptance tests from the spec alone (`spec_to_tests.py`). After: runs the suite, gives the PASS/FAIL verdict; a FAIL needs proof. Writes test files only |
| **QA Reviewer** | `agents/qa-reviewer.md` | Read-only review of the diff (bugs, numerics, edge cases, missing tests; no style). Read/Grep/Glob on haiku |
| **Technical Writer** | `agents/technical-writer.md` | Produces theory and reference documentation in `_docs/theory/` after PM acceptance |
| **On-Call Engineer** | `agents/oncall-engineer.md` | Fixes CI/CD, infrastructure, and tooling failures; initialises new GitHub repos |
| **Refactoring Reviewer** | `agents/refactoring-reviewer.md` | Reviews existing code and produces a prioritized refactoring roadmap |

---

## The Pipeline

```
[You: Ideator]
      │
      │  Write a *.todo.md file
      ▼
┌─────────────┐
│     PM      │  Grooms task → writes spec → *.groomed.md
│  (Job 1)    │  ── Stops if spec is ambiguous → asks you ──►
└──────┬──────┘
       │
       ▼
┌─────────────┐
│     SWE     │  Reads spec → implements → writes tests → *.in-progress.md
│             │  ── Stops if spec is unclear → asks you ──►
└──────┬──────┘
       │
       ▼
┌─────────────┐
│     QA      │  Runs tests → verifies each criterion → appends QA report
│             │  ── FAIL: goes back to SWE (max 3 cycles) ──►
└──────┬──────┘
       │  PASS
       ▼
┌─────────────┐
│     PM      │  Reviews from user perspective → ACCEPT or REJECT
│  (Job 2)    │  ── REJECT: goes back to SWE with reasons ──►
└──────┬──────┘
       │  ACCEPT
       ▼
┌─────────────┐
│ TechWriter  │  Writes theory doc in _docs/theory/
│             │  (only when domain warrants it)
└──────┬──────┘
       │  DOCS DONE
       ▼
[You: Ideator]
      │
      │  Review commit, approve push
      ▼
   tracker/done/
```

---

## Where You (the Ideator) Must Intervene

These are the **mandatory human gates**. The pipeline will explicitly pause and wait for your input at each one.

### Gate 1 — Task Creation (always)
**When**: Before the pipeline starts.
**What you do**: Write a `*.todo.md` file describing what you want built. It can be rough — the PM will refine it.
**Why it's yours**: You define the problem. No agent invents requirements.

### Gate 2 — Ambiguous Spec (as needed)
**When**: The PM or SWE finds the spec ambiguous during grooming or implementation.
**What you do**: Answer the question(s) appended under `## Agent Questions` in the task file.
**Why it's yours**: Only you know the intent behind the requirement.
**How to recognize it**: The PM outputs `GROOMED — BLOCKED: questions in task file.` or the SWE pauses with `SWE BLOCKED: clarification needed.`

The PM answers the SWE's and QA's questions first, from the spec, the docs and the code. You only get the ones that are left.

### Gate 2b — Acceptance Tests (always, before the code)
**When**: The spec is groomed, and QA has written `tests/acceptance/issue_N.py` from it.
**What you do**: Read the tests. Say `yes`, give remarks, or say `without` for a task with nothing to test.
**Why it's yours**: These tests decide what "done" means. The SWE cannot change them.
**How to recognize it**: `/execute` prints `EXECUTE WAITING: acceptance tests of issue #N`.

### Gate 3 — PM Acceptance Review (always)
**When**: After QA passes, the PM does a final review.
**What the PM does**: Accepts or rejects from the user's perspective.
**What you do**: After PM accepts, review the commit diff and approve the push to your repository.
**Why it's yours**: You own the repository. No agent pushes code without your explicit approval.
**How to recognize it**: The PM outputs `ACCEPTED: tracker/done/NNN-... — ready to commit.`

### Gate 4 — QA Cycle 3 Escalation (as needed)
**When**: A task has failed QA three times in a row.
**What you do**: Read the QA report, decide whether to rethink the spec or approach.
**Why it's yours**: Three cycles means the problem is likely in the spec or a fundamental constraint — human judgment needed.
**How to recognize it**: QA outputs `QA CYCLE 3 FAIL — escalate to human.` The breaker then refuses to launch anything for this issue (exit 6) until you reset it.

### Gate 5 — Refactoring Scope (when using refactoring-reviewer)
**When**: Before the refactoring reviewer starts.
**What you do**: Tell it what scope to review (a file, a module, or the full project).
**Why it's yours**: Refactoring scope defines what gets touched; wrong scope = wasted work.

### Gate 6 — Refactoring Task Approval (when using refactoring-reviewer)
**When**: After the refactoring reviewer delivers its report.
**What you do**: Read the prioritized findings, decide which refactoring tasks to actually create in the tracker.
**Why it's yours**: Not all findings need to be acted on immediately; you set the priorities.

### Gate 7 — Repo Initialisation (once per project)
**When**: Before the On-Call engineer creates the GitHub repo.
**What you do**: Confirm repository visibility (public/private), default branch name, whether a `develop` branch is needed, and whether branch protection rules should be applied.
**Why it's yours**: These are permanent decisions about your repository — wrong visibility on a public repo cannot be undone quietly.
**How to trigger it**: `claude --agent oncall-engineer "Initialise the GitHub repo for /path/to/project"`

---

## Quick Start

> **Important**: Steps must be followed in order. Each step depends on the previous one completing successfully.

Pick the tracker mode you want and follow the matching track end-to-end:

| Mode | Best for | Quick Start |
|---|---|---|
| **File** | Solo work, ephemeral experiments, offline | [§ Quick Start — File mode](#quick-start--file-mode) |
| **GitHub Issues** | Open-source projects, GitHub-native teams, public roadmaps | [§ Quick Start — GitHub Issues mode](#quick-start--github-issues-mode) |
| **Azure DevOps Boards** | Microsoft / enterprise stacks, ADO-tracked engagements | [§ Quick Start — Azure DevOps Boards mode](#quick-start--azure-devops-boards-mode) |

All three tracks share the same agents and the same `/execute` skill. Only the underlying transport — file renames, GitHub Issues + Project board, or ADO work-item tags — differs.

---

### Quick Start — As a plugin (Claude Code, preview)

The project keeps only what describes it: `.claude/settings.json`, `.claude/project.env`, `.claude/rules/`, `CLAUDE.md` and `tracker/`. Agents, skills, hooks and scripts come from the `dev-team` plugin and are updated with it.

```
/plugin marketplace add anthropics/claude-plugins-official
/plugin install dev-team --marketplace dilubiga/dev-team-public --scope project
/dev-team:init quant-finance
```

- **The first line is for superpowers**, which dev-team needs. Claude Code adds Anthropic's marketplace by itself, but only the first time it is opened in a terminal; without it, dev-team installs and then fails to load. `/plugin` must show both plugins enabled. From a shell, use `claude plugin …` with the same words.
- **Install it at project scope**, not for all your projects: its guards also protect `CLAUDE.md`, `.github/workflows/` and other configuration files in every project where it is enabled.
- The commands become `/dev-team:execute` and `/dev-team:verify`. The team's scripts are called by name, `dev_team verify.py`, whatever the plugin's version.
- **From copied files:** commit, then run `python agent-playbook/scripts/migrate_to_plugin.py /path/to/project` from a clone. It reports first; `--apply` moves the old copies to a backup folder and keeps your settings. It refuses while one of the team's files is customised.
- **Copilot** needs files in the repository: use the copying mode below.
- Permission rules (`deny`, `ask`) and `.claude/rules/` cannot come from a plugin. A new version does not change them in your project.
- **superpowers** is a dependency, installed with the plugin from Anthropic's `claude-plugins-official` marketplace. There is no version range: superpowers tags its releases `v7.1.0`, and a range needs `superpowers--v7.1.0`. The marketplace pins a commit, so its maintainers decide when the version moves. If superpowers is removed, Claude Code disables dev-team too, **guards included**: `run_headless.py` then finds no agent and starts nothing, but an open session only shows a plugin error. Cost: about 1,600 tokens per session for the two plugins, then 1,000 to 6,000 for each skill an agent loads.
- To try a local clone, load both: `claude --plugin-dir /path/to/dev-team-public/agent-playbook --plugin-dir /path/to/superpowers`, with `DEV_TEAM_PLUGIN_DIRS=/path/to/superpowers` set, so the agents started by `/dev-team:execute` get it too.

### Quick Start — File mode

Simplest path. No remote, no auth. Tasks live as markdown files under `tracker/`.

#### 1. Bootstrap a new project

Run from the **repo root** (`dev-team-public/`), not from `agent-playbook/`:

```bash
bash ./agent-playbook/scripts/init-project.sh /path/to/your-project quant-finance
# Template options: quant-finance | web-app | cli-tool | data-pipeline
```

Verify before moving on:

```bash
ls -A /path/to/your-project
# Expect: .claude  .github  .worktreeinclude  CLAUDE.md  _docs  tracker
```

#### 2. Fill in CLAUDE.md

Open `/path/to/your-project/CLAUDE.md` and fill in:
- Project name and overview
- Tech stack
- Commands (defaults are pre-filled)
- Architecture notes
- Non-obvious conventions
- Leave `tracker:` at its `file` default

#### 3. Create your first task

```bash
cp .claude/templates/task.todo.md tracker/001-my-first-feature.todo.md
# Edit the file with your task description (see templates/task.todo.md for the shape)
```

#### 4. Run the pipeline

In Claude Code, from your project directory:

```bash
/execute
```

Done. Skip to [Code review](#code-review-any-mode) if you also want to run the refactoring reviewer.

---

### Quick Start — GitHub Issues mode

#### 0. Create the GitHub Project and repo (once per project family)

```bash
# Create project board + repo and link them in one step:
bash ./agent-playbook/scripts/gh-setup.sh \
  --owner <your-github-user> \
  --project <your-project-name> \
  --repo <your-repo>

# Private repo with description:
bash ./agent-playbook/scripts/gh-setup.sh \
  --owner <your-github-user> \
  --project <your-project-name> \
  --repo <your-repo> \
  --private \
  --description "<your-repo-description>"

# Repo already exists — just link it to the project:
bash ./agent-playbook/scripts/gh-setup.sh \
  --owner <your-github-user> \
  --project <your-project-name> \
  --repo <your-repo> \
  --link-only
```

> If the script fails on the project step, refresh your `gh` scopes:
> `gh auth refresh -h github.com -s project,read:project`

#### 1. Bootstrap with `--github`

```bash
bash ./agent-playbook/scripts/init-project.sh /path/to/your-project quant-finance --github

# Windows (PowerShell + Git Bash):
bash ./agent-playbook/scripts/init-project.sh "/c/Users/<you>/projects/your-project" quant-finance --github
```

#### 2. Fill in CLAUDE.md and `.claude/project.env`

In `CLAUDE.md`: project name / overview / tech stack / architecture / domain rules. Set `tracker: github-issues`.

In `.claude/project.env`, `init-project.sh` already filled in `GH_OWNER` from `gh api user`. Resolve and fill in:
- `GH_REPO`, `GH_PROJECT_NUMBER`, `GH_PROJECT_ID`
- The `GH_FIELD_*`, `GH_PIPELINE_*`, `GH_AGENT_*`, `GH_STATUS_*` IDs

The exact `gh project field-list` commands that produce each ID are documented in the per-project `.claude/PORTING.md` §4 (also seeded by `init-project.sh`).

#### 3. Initialise the repo (On-Call agent)

```bash
cd /path/to/your-project
claude --agent oncall-engineer "Initialise the repo for $(pwd)"
```

The agent verifies `gh auth status`, asks for repo visibility / branch structure / protection rules, runs `git init`, creates `.gitignore`, makes the initial commit, runs `gh repo create` + optional Project board create/link, and runs `init-github-tracker.sh` to seed labels.

#### 4. Create your first issue

```bash
source .claude/env.sh
tracker_create_issue \
  --title "My first feature" \
  --body "Description of what needs to be done" \
  --type feature --priority medium --role pm --state needs-grooming
```

#### 5. Run the pipeline

```bash
/execute
```

---

### Quick Start — Azure DevOps Boards mode

**Prerequisites** (the playbook does not create these — provision them in the ADO web UI first):
- An ADO **organization, project, and Azure Repos repository** that already exist
- `az` CLI authenticated (`az login` — or `AZURE_DEVOPS_EXT_PAT` exported for headless / CI)
- `azure-devops` extension installed: `az extension add --name azure-devops`
- Process template should be **Agile** (default). Scrum / CMMI / Basic require setting `AZ_STATE_*` env vars in `.claude/project.env` — see [PORTING.md.template](agent-playbook/templates/PORTING.md.template) §4-AZ c.

#### 0. Verify the existing ADO project / repo and emit the env block

```bash
bash ./agent-playbook/scripts/azdo-setup.sh \
  --org <your-azure-org> \
  --project <your-azure-project> \
  --repo <your-azure-repo>
```

This verifies connectivity, then prints the `AZ_*` export block to paste into `.claude/project.env` in step 2.

#### 1. Bootstrap with `--azure`

```bash
bash ./agent-playbook/scripts/init-project.sh /path/to/your-project quant-finance --azure
```

#### 2. Fill in CLAUDE.md and `.claude/project.env`

In `CLAUDE.md`: project name / overview / tech stack / architecture / domain rules. Set `tracker: azure-boards` and fill in the `azdo_*` block (org / project / repo, plus optional area-path / iteration-path / work-item-type).

In `.claude/project.env`, paste the `AZ_*` exports printed by `azdo-setup.sh` in step 0. Optionally set `AZ_STATE_*` if your process template isn't Agile.

#### 3. Initialise the repo (On-Call agent)

```bash
cd /path/to/your-project
claude --agent oncall-engineer "Initialise the repo for $(pwd)"
```

The agent verifies `az` auth + the extension, asks about branch structure (no public/private question — ADO repos inherit project visibility), runs `git init`, creates `.gitignore`, makes the initial commit, adds the existing Azure Repos repository as `origin`, pushes, and runs `init-azure-tracker.sh` to verify the end-to-end connection.

#### 4. Create your first work item

```bash
source .claude/env.sh
tracker_create_issue \
  --title "My first feature" \
  --body "Description of what needs to be done" \
  --type feature --priority medium --role pm --state needs-grooming
```

Same `tracker_*` verb as GitHub mode — the dispatcher routes to the Azure backend automatically.

#### 5. Run the pipeline

```bash
/execute
```

---

### Code review (any mode)

The refactoring reviewer is invoked manually, not by `/execute`. It works the same in all three modes.

```bash
claude --agent refactoring-reviewer "Review the src/pricing/ module"
```

The reviewer is read-only: its report is its final message. Save it as `tracker/refactor-review-<date>.md`, choose the tasks to keep (Gate 6), then have the PM create them in whichever backend the project uses:

```bash
claude --agent product-manager "Create refactoring tasks REFACTOR-01 and REFACTOR-03 from tracker/refactor-review-<date>.md"
```

---

## Coding Standards

All agents follow the standards in `rules/*.md`, deployed to each project's `.claude/rules/` by `init-project.sh`.
Claude Code loads `general.md` every session and `python.md` / `tests.md` only when a matching file is touched (frontmatter `paths:`).
`make build` generates the same text for Copilot: `copilot-instructions.md` (global) and `copilot/instructions/*.instructions.md` (path-scoped `applyTo`).
The canonical source is:
```
agent-playbook/rules/
```

Key standards:
- Python-first, frozen dataclasses, full type hints (PEP 484)
- Polars over pandas; `np.random.default_rng()` always
- pytest with Arrange–Act–Assert, `test_<unit>__<scenario>__<expected>` naming
- Google-style docstrings, `logging` module (never `print`)
- SOLID design principles

---

## Portability — How the Team Stays Project-Agnostic

The agent files in `agents/` contain **no project-specific identifiers** —
no GitHub usernames, no project IDs, no field/option IDs. Every variable
that changes between projects is exported by `.claude/env.sh`, which
auto-sources `.claude/project.env` at the start of every agent run.

**What lives in `project.env`:**
- `GH_OWNER`, `GH_REPO`, `GH_PROJECT_NUMBER`, `GH_PROJECT_ID` — repo and board identity
- `GH_FIELD_PIPELINE`, `GH_FIELD_AGENT`, `GH_FIELD_STATUS`, `GH_FIELD_QA_CYCLE` — board field IDs
- `GH_PIPELINE_*`, `GH_AGENT_*`, `GH_STATUS_*` — single-select option IDs

> **Install superpowers** (one-time, host-wide):
> - **Claude Code:** `/plugin install superpowers@claude-plugins-official`
> - **Other tools** (Copilot CLI, etc.): `git clone https://github.com/obra/superpowers ~/superpowers`
>
> With the dev-team plugin, superpowers is a dependency: it is installed at the same time.

A SessionStart hook (`hooks/load_env.py`) loads `.claude/env.sh`, then `project.env`, into every Bash command: agents never source it themselves.

In github-issues mode, agents address the GitHub board with
`${GH_PROJECT_ID}`, `${GH_FIELD_PIPELINE}`, etc. — never with literal IDs.
(File mode needs none of these.)

**What every agent references for process discipline:**

Each agent's prompt includes a "Superpowers Skills" table that maps
specific workflow steps to obra/superpowers skills, called
by name with the `Skill` tool: `superpowers:<skill>`. Examples:

| Agent | Skill | When |
|---|---|---|
| product-manager | `brainstorming`, `writing-plans` | grooming |
| product-manager | `verification-before-completion` | acceptance review |
| software-engineer | `test-driven-development` | implementation |
| software-engineer | `systematic-debugging` | debugging failures |
| software-engineer | `verification-before-completion` | before reporting done |
| software-engineer | `receiving-code-review` | rework after QA fail |
| tester | `verification-before-completion` | running tests / writing report |
| tester | `systematic-debugging` | investigating failures |
| refactoring-reviewer | `requesting-code-review` | review report |
| oncall-engineer | `systematic-debugging`, `verification-before-completion` | incident response |

To port the team to a new project: run `init-project.sh`, then walk through
the per-project `.claude/PORTING.md` checklist. The script auto-detects
your GitHub username via `gh api user`; everything else is documented.

---

## Guardrails — What the Team Can't Do

Prompts say what agents *should* do; these layers make the critical rules hold even when a model slips.

| Layer | Where | What it does |
|---|---|---|
| **Tool lists** | `tools:` in each agent's frontmatter | The QA reviewer only has Read, Grep and Glob: "never fixes code" is a capability, not a request. Roles that need Write are held by the role guards below. |
| **Role guard, shell** | `hooks/guard_bash.py`, declared once in `.claude/settings.json` | Runs before every Bash call. The role comes from `agent_type` (`tester` or `dev-team:tester`); your own session and other agents are left alone. Policy below. |
| **Role guard, files** | `hooks/guard_write_scope.py` + `.claude/write-scopes.json` | What each role may write, with Write/Edit or through the shell. Adapt the JSON to the project; only a human can change it. |
| **Code owners** | `.github/CODEOWNERS` (from `templates/CODEOWNERS.template`) | A suggestion: takes effect once the main branch requires code-owner review. |
| **Team permissions** | `.claude/settings.json` (from `templates/settings.json.template`) | Applies to everyone in the project, human included: routine toolchain allowed; push / `rm` / `gh` / `az` / installs ask first; force-push, hard reset, `--no-verify` and secret files (`.env`, keys, `~/.ssh`, cloud, npm, GitHub and git credentials) denied. |
| **Sandbox** (macOS, Linux, WSL2) | `sandbox` in the same file | Bash can only write inside the project and can't read those credentials, whatever the program. **Not available on native Windows**, where the layers above are all you have. |
| **Pre-commit verdict** | `/verify` (`scripts/verify.py`) | One OK/KO from ruff, mypy, pytest and the oracle manifest. For ruff, only the errors the change adds count; older ones are reported without blocking. `/execute` runs it before offering a commit. Only a human can accept an oracle change (`--write-manifest`). |
| **Model sentinel** | `hooks/model_sentinel.py` (PostToolUse, Stop, SubagentStop) | Logs the model of every turn in `.claude/model-log.jsonl` and warns when it is not the expected one. Subagents are compared with their `model:`; the main session with `CLAUDE_EXPECTED_MODEL`, to set in the `env` block of `.claude/settings.local.json`. Use a full model ID to catch a fallback to an older version. Read the log with `scripts/model_report.py`. |
| **Unattended runs** | `scripts/run_headless.py` | `claude -p` with turn and dollar limits (built in for each role with `--agent <role>`, mandatory otherwise), an explicit permission mode, one line per run in `logs/headless.jsonl`, and an exit code: 1 error, 3 blocked, 4 wrong model, 5 handoff refused, 6 task stopped. |
| **Evidence at each handoff** | `scripts/handoff_gate.py` + `hooks/evidence_log.py` | `SWE COMPLETE` and `QA PASS` need a green last test run, unchanged code since, and the exact count; `QA PASS` needs the whole suite; `QA FAIL` needs tests that really ran. Files changed out of the role's scope, or a commit, refuse the handoff too. Added `noqa`, `skip`… are reported. Don't edit the checkout during a run: your changes would be taken for the agent's. |
| **Acceptance tests** | `scripts/acceptance.py` | Written by QA from the spec, before the code; approved when a human has them committed. `issue_N.py` stays out of the suite while the task is in progress, then becomes `test_issue_N.py`. A run that changes them is refused, and `QA PASS` needs them green |
| **Budget and places** | `scripts/batch.py` | One `/execute` spends at most `execute_budget_usd`; a role that does not fit is not launched (exit 7). At most `max_parallel` agents at once, and one per checkout: a second one waits |
| **One worktree per task** | `scripts/task_worktrees.py` | With `max_parallel` above 1, tasks do not share files. A finished task is merged with the others and checked before your checkout moves; on a conflict or a red test, nothing moves |
| **Breaker per task** | `scripts/breaker.py` | After 3 returns (QA FAIL or PM REJECTED), or 2 failed runs in a row of the same role, nothing more is launched for that issue; the others carry on. See the stopped tasks with `python .claude/scripts/breaker.py status`. Once the cause is fixed, a human runs `python .claude/scripts/breaker.py reset --label issue-7`, then unblocks the issue. |
| **Upgrade** | `scripts/upgrade_project.py` | Brings an existing project to this version: adds missing files, replaces the ones never customised, lists the rest for review. Report only unless `--apply`. Re-running `init-project.sh` alone would leave the new hooks undeclared. |
| **Reports** | `hooks/allow_report.py` (PermissionRequest) | Answers yes when Claude Code asks before one tracker call that only publishes literal text (comment, new issue, block). In `claude -p` nobody else could, and the report was lost. Silent for any other command. |
| **Environment hook** | `hooks/load_env.py` (SessionStart) | Loads `.claude/env.sh` into every Bash command, so agents call `tracker_*` and `run_pytest` plainly and allow rules can match them. |

**Guard hook policy:**

| Command | on-call engineer | every other agent |
|---|---|---|
| `gh …` / `az …` directly | allowed | **denied** — use `tracker_*` verbs |
| `git push` | asks the human | **denied** (Gate 3 is the human's) |
| `git commit`, `merge`, `rebase`… | allowed | **denied** (the orchestrator commits) |
| force / mirror push, deleting remote branches | **denied** | **denied** |
| `git reset --hard`, `git clean -f`, `git commit --no-verify` | **denied** | **denied** |
| `rm -r` of `/`, `~`, `.`, `*` | **denied** | **denied** |
| `git checkout .` / `git restore .` | asks | asks |

| Role | May write (defaults of `.claude/write-scopes.json`) |
|---|---|
| product-manager, qa-reviewer, refactoring-reviewer | nothing (the PM writes through `tracker_*`) |
| software-engineer | everything except test, lint, type and coverage settings, and `tests/acceptance/` |
| tester | test files |
| technical-writer | `_docs/`, except the process documents |
| oncall-engineer | configuration, CI, dependencies, `.gitignore`; never `src/`, tests, hooks or settings |

`.github/workflows/`, `.claude/` and the oracles stay closed to every agent, on-call included.

The guard sees through `sudo`, `env X=1`, pipes, `&&`/`;`, `$(…)`, backticks and `bash -c '…'`, and ignores heredoc bodies and quoted strings (so a QA report *mentioning* `gh` is fine). It is a seatbelt, not a sandbox: it stops accidents, not a determined adversary. Change the policy in `hooks/guard_bash.py`; tests are in `hooks/tests/` (`make test-hooks`).

> **Trust first**, also for `claude -p`: `run_headless.py` tells you when a run failed because the folder is not trusted. Claude Code runs project hooks and applies project allow rules only after you accept the folder's trust prompt. Deny and ask rules apply regardless.
>
> **Copilot:** chat modes don't carry these hooks yet; the guard is Claude Code–only for now.

---

## File Structure Reference

```
agent-playbook/
├── README.md                          ← You are here
├── .claude-plugin/plugin.json          ← Plugin manifest (the marketplace is at the repository root)
├── hooks/                             ← Guards and logs; hooks.json declares them for the plugin
├── copilot-instructions.md            ← Coding standards (portable)
├── agents/
│   ├── product-manager.md             ← PM agent (grooming + acceptance)
│   ├── software-engineer.md           ← SWE agent (implementation + tests)
│   ├── tester.md                      ← QA agent (spec-derived tests + verdict)
│   ├── qa-reviewer.md                 ← read-only diff reviewer (haiku)
│   ├── technical-writer.md            ← Tech-writer agent (theory docs in _docs/theory/)
│   ├── oncall-engineer.md             ← On-Call agent (CI/CD + infra)
│   └── refactoring-reviewer.md        ← Refactor agent (review + roadmap)
├── process/
│   ├── PROCESS.md                     ← Pipeline rules (single source of truth)
│   ├── TRACKER-GUIDE.md               ← File-based task tracking guide
│   ├── GITHUB-TRACKER-GUIDE.md        ← GitHub Issues tracking guide
│   └── AZURE-TRACKER-GUIDE.md         ← Azure DevOps Boards tracking guide
├── lib/
│   └── tracker/                       ← Tracker abstraction (deployed to .claude/lib/tracker/)
│       ├── tracker.sh                 ← Dispatcher; sourced by .claude/env.sh
│       ├── _common.sh                 ← Shared logging/helpers
│       ├── tracker_file.sh            ← File-based backend (full implementation)
│       ├── tracker_github.sh          ← GitHub Issues backend (full implementation)
│       └── tracker_azure.sh           ← Azure Boards backend (prepare a project with scripts/azdo-setup.sh, check it with scripts/init-azure-tracker.sh)
├── skills/                            ← Served by the plugin, or copied to .claude/skills/
│   ├── execute/                       ← the pipeline
│   ├── verify/                        ← checks before a commit
│   └── init/                          ← sets a project up for the plugin (never copied)
├── templates/
│   ├── skill/SKILL.md                 ← Model for a new skill
│   ├── task.todo.md                   ← Blank task template
│   ├── CLAUDE.md.template             ← Per-project CLAUDE.md skeleton
│   ├── env.sh.template                ← Toolchain bindings (auto-sources project.env)
│   ├── project.env.template           ← Per-project GitHub-project IDs + skills path
│   ├── PORTING.md.template            ← Per-project setup checklist
│   ├── settings.json.template         ← Shared team permission policy (allow / ask / deny)
│   ├── python-starter/                ← pyproject.toml and .gitignore for a new Python project
│   └── qa-standards/
│       ├── quant-finance.md
│       ├── web-app.md
│       ├── cli-tool.md
│       └── data-pipeline.md
└── scripts/
    ├── batch.py                       ← How many agents at once, and the budget of one /execute
    ├── task_worktrees.py              ← One worktree per task, and its way back
    ├── migrate_to_plugin.py           ← Moves a project from copied files to the plugin
    ├── init-project.sh                ← Bootstrap script for new projects (auto-detects GH_OWNER via gh api user)
    ├── init-github-tracker.sh         ← Create GitHub labels + Project fields
    ├── init-azure-tracker.sh          ← Verify ADO connection + print tag vocabulary (no seeding needed)
    ├── gh-setup.sh                    ← Create GitHub Project + repo and link them
    ├── azdo-setup.sh                  ← Verify existing ADO project/repo and emit AZ_* env block
    └── lib/
        └── find-python.sh             ← Shared Python-interpreter resolver
```

The **per-project** `.claude/` layout that Claude Code actually reads:

```
<project>/
├── CLAUDE.md                          ← Per-project config (filled in by you)
└── .claude/
    ├── agents/                        ← Subagents (copied verbatim by init-project.sh)
    │   ├── product-manager.md
    │   ├── software-engineer.md
    │   ├── tester.md
    │   ├── qa-reviewer.md
    │   ├── technical-writer.md
    │   ├── oncall-engineer.md
    │   └── refactoring-reviewer.md
    ├── skills/                        ← /execute and /verify
    ├── rules/                         ← Coding standards, loaded by path
    ├── scripts/                       ← run_headless.py, verify.py, batch.py, breaker.py…
    ├── oracles.txt, write-scopes.json ← Read-only references; what each role may write
    ├── lib/tracker/                   ← Tracker abstraction (dispatcher + backends)
    ├── templates/                     ← Task and QA standards templates
    ├── env.sh                         ← Sourced by every agent; loads project.env,
    │                                    derives TRACKER_BACKEND from CLAUDE.md,
    │                                    sources lib/tracker/tracker.sh
    ├── project.env                    ← GitHub-project IDs + skills path (per-project)
    ├── PORTING.md                     ← Per-project setup checklist
    ├── settings.json                  ← Team permission policy (commit it)
    ├── hooks/                         ← guard_bash.py, guard_write_scope.py (per role), guard_oracle.py, trim_output.py, stop_pytest.py, model_sentinel.py, allow_report.py
    └── copilot-instructions.md
```

> Claude Code finds `/execute` and `/verify` in `.claude/skills/`. `.claude/commands/` is the older location: it still works, but a skill of the same name wins.

---

## GitHub Issues Mode

The playbook supports a **dual-mode tracker**: file-based (default) or GitHub Issues.

### When to Use Which

| Use Case | Recommended Mode |
|---|---|
| Small / experimental projects | File-based |
| Single-repo, solo developer | File-based |
| Multi-repo or team projects | GitHub Issues |
| Long-running projects with many tasks (20+) | GitHub Issues |
| Want visibility on GitHub web UI | GitHub Issues |

### How It Works

In GitHub Issues mode:
- **Tasks are GitHub Issues** instead of `*.todo.md` files
- **Pipeline states are labels** (`needs-grooming`, `ready-for-dev`, `in-progress`, etc.) instead of file renames
- **Specs, reports, and QA results are posted as issue comments** instead of appended to the task file
- **The project board** tracks everything (project number depends on which board you set up — `https://github.com/users/<your-github-user>/projects/<your-project-number>`)

The pipeline logic is identical — PM grooms, SWE implements, QA verifies, PM accepts — only the transport layer changes.

### Team Identity

All agents run under **your** `gh` credentials (the ideator's GitHub account). There are no separate GitHub accounts for PM, SWE, or QA. Each agent identifies itself by signing its comments:

```
## Implementation Report — SWE Agent
## QA Report — QA Agent
## Acceptance Review — PM Agent
```

Your `CLAUDE.md` is the single place that names you as the ideator and project owner. The `repo:` and `project:` fields tell agents which GitHub repo and Project board to operate on.

### How Agents Automatically Pick Up Work

Agents do **not** run in the background watching for new issues. The mechanism is:

1. **You run `/execute`** (or it loops automatically within a batch)
2. The orchestrator scans open issues by label state
3. It picks issues in **priority order**: `priority-high` > `priority-medium` > `priority-low`
4. Within the same priority, lowest issue number is picked first
5. The orchestrator dispatches the right agent based on the label:

| Issue Label | Agent Dispatched | Agent Does |
|---|---|---|
| `needs-grooming` + `role-pm` | PM | Reads issue, researches code, posts groomed spec as comment |
| `ready-for-dev` + `role-swe` | SWE | Reads spec comment, implements, posts impl report |
| `ready-for-qa` + `role-qa` | QA | Runs tests, posts QA report, sets PASS/FAIL |
| `ready-for-acceptance` + `role-pm` | PM | Reviews from user perspective, ACCEPT/REJECT |
| `rework-needed` + `role-swe` | SWE | Reads QA/PM failure notes, fixes, re-submits |
| `blocked` + `role-human` | **You** | Answer the question in the issue comments |

The loop continues until the backlog is empty or a human gate is hit.

### GitHub Project Board Fields

If a Project board is configured, you also get a visual kanban with these fields:

| Field | Values | Updated by |
|---|---|---|
| **Pipeline** | Backlog, Development, QA, Acceptance, Documentation, Done, Blocked | Orchestrator + agents |
| **Priority** | High, Medium, Low | You (on issue creation) — also surfaced as `priority-*` labels |
| **Agent** | PM, SWE, QA, TechWriter, On-Call, Human | Orchestrator + agents |
| **Status** | Backlog, Ready, In progress, In review, In documentation, Done | Orchestrator + agents |
| **QA Cycle** | 1, 2, 3 | SWE + QA |

Create these fields by running:
```bash
bash scripts/init-github-tracker.sh <your-github-user>/<your-repo> <your-project-number>
```

### Setup

```bash
# Bootstrap a project with GitHub Issues mode
bash scripts/init-project.sh /path/to/project quant-finance --github
```

This will:
1. Copy the agent files and the tracker abstraction (`.claude/lib/tracker/`) into the new project
2. Copy the `execute` and `verify` skills into `.claude/skills/`
3. Create all pipeline labels on the repo via `init-github-tracker.sh`
4. Set `tracker: github-issues` in the generated `CLAUDE.md`. `.claude/env.sh` reads this line at startup and exports `TRACKER_BACKEND=github-issues` for the agent team — agents never touch `gh` directly; they call `tracker_*` verbs that route to the right backend.

### Setting Up Labels Manually

If you want to add GitHub Issues support to an existing file-based project:

```bash
# Create all pipeline, priority, and role labels on a repo
bash scripts/init-github-tracker.sh <your-github-user>/<your-repo>
```

### Creating Your First Task

```bash
gh issue create \
  --title "Your first task" \
  --body "Description of what needs to be done" \
  --label "needs-grooming,priority-medium,role-pm" \
  --project "<your-github-user>/<your-project-number>"
```

Then run `/execute` in Claude Code — the GitHub-aware agents will pick it up.

See `process/GITHUB-TRACKER-GUIDE.md` for all `gh` commands and the full label reference.

---

## Azure DevOps Boards Mode

The team supports Azure DevOps Boards as a third tracker backend. The pipeline
semantics — state machine, role boundaries, QA cycle limit, dormant backlog —
are identical to GitHub mode. The transport layer differs: tags on work items
replace labels, the work-item Comments REST API replaces issue comments, and
WIQL queries replace `gh issue list`.

### How it works

Same pipeline as GitHub mode (PM grooms → SWE implements → QA verifies → PM accepts → TechWriter docs). Agents call `tracker_*` verbs; the `lib/tracker/tracker_azure.sh` backend translates them into `az boards` subcommands and direct REST calls for comments. Agents are **mode-agnostic**: the same prompt runs against file, GitHub, or Azure backends.

### Setup

The end-to-end Azure setup walk-through lives in [Quick Start — Azure DevOps Boards mode](#quick-start--azure-devops-boards-mode) above. Reference docs:

- [`process/AZURE-TRACKER-GUIDE.md`](process/AZURE-TRACKER-GUIDE.md) — tag vocabulary, transition matrix, quick-reference verb list
- [`templates/PORTING.md.template`](templates/PORTING.md.template) §4-AZ — env-var resolution and `AZ_STATE_*` overrides for non-Agile process templates
- [`USER-INPUTS.md`](USER-INPUTS.md) §3-AZ — canonical placeholder / env-var table

---

## Discovery Issues

Agents can create **new backlog items** when they discover problems outside the scope of their current task — bugs in adjacent code, tech debt, missing edge cases, security concerns, etc.

### How It Works

1. The SWE, QA, or Refactoring Reviewer discovers an issue while working on their current task
2. They create a new backlog item (file-based `*.todo.md` or GitHub Issue) with a `[DISCOVERY]` prefix
3. They log the discovery in their report and continue with their original task
4. The PM will groom the discovery issue in a future pipeline cycle, just like any other task

### Rules

- **Never fixed inline** — the discovering agent does not expand the scope of their current task
- **Never self-assigned** — discovery issues go through PM grooming before anyone acts on them
- **Always includes evidence** — file path, line number, test name, or command that revealed the issue
- **Priority** — `high` only for security or data-loss risks; `medium` for everything else

### Which Agents Can Create Discovery Issues

| Agent | Typical Discoveries |
|---|---|
| **SWE** | Bugs in adjacent code, tech debt, naming inconsistencies |
| **QA** | Test gaps outside current scope, security concerns, documentation gaps |
| **Refactoring Reviewer** | Each proposed refactoring task from a code review |

PM and On-Call do not create discovery issues — PM creates tasks via grooming; On-Call creates tasks only for infrastructure incidents.

See `process/PROCESS.md` § 8 for the full specification.

---

## Adding New Skills

Skills are custom slash commands (e.g. `/execute`, `/verify`) that Claude Code loads from `.claude/skills/<name>/SKILL.md` in the project directory. The `agent-playbook/skills/` tree is the **source library** — it holds canonical `SKILL.md` files. To make a skill available in a project, it must be deployed to `.claude/skills/<name>/SKILL.md`.

### Adding a skill to the playbook (source)

1. Copy [`templates/skill/`](templates/skill/) to `agent-playbook/skills/<your-skill>/` and edit `SKILL.md`. The template covers the four required sections (pre-flight, workflow, error handling, "what this does NOT do") and points at `execute/SKILL.md` as a fully worked example.
2. Update the YAML frontmatter — `name:` must match the directory name; `description:` is the one-liner shown in `/help`.
3. If the skill relies on specific agent behaviour, document it in `process/PROCESS.md`.
4. **No edits to `init-project.sh` needed.** The bootstrap script globs `skills/*/SKILL.md` and deploys each to `.claude/skills/<name>/SKILL.md` automatically. The plugin serves it as `/dev-team:<name>`.

### Deploying a skill to a project

`.claude/commands/<name>.md` is the legacy location. It still works, but if both exist the skill wins. `/verify` replaces the command of the same name bundled with Claude Code.

For projects bootstrapped *before* the new skill was added, copy it manually:

```bash
mkdir -p /path/to/project/.claude/skills/<name>
cp agent-playbook/skills/<name>/SKILL.md /path/to/project/.claude/skills/<name>/
```

For new projects, `init-project.sh` handles this for every skill in `skills/`.

---

## Onboarding Checklist

> **Tip:** for the canonical list of every placeholder, env var, and manual edit, see `USER-INPUTS.md`.

### File-Based Mode (default)
- [ ] Run `init-project.sh` to copy agents and templates to the new project
- [ ] Open Claude Code in the project once and **accept the trust prompt** — until you do, the agents' guard hooks don't run and `settings.json` allow rules are ignored
- [ ] Fill in `CLAUDE.md` (project name, tech stack, architecture, QA standards)
- [ ] Verify the path to `copilot-instructions.md` is correct in `CLAUDE.md`
- [ ] Run On-Call agent to initialise the local git repo (`git init` + initial commit — no remote, no visibility or protection questions)
- [ ] Create your first `*.todo.md` task in `tracker/`
- [ ] Run `/execute` and respond to any agent questions at the gates above

### GitHub Issues Mode
- [ ] Run `gh-setup.sh` to create the GitHub Project board + repo (or pass `--link-only` if the repo already exists)
- [ ] Run `init-project.sh /path/to/project [qa-template] --github`
- [ ] Open Claude Code in the project once and **accept the trust prompt** — until you do, the agents' guard hooks don't run and `settings.json` allow rules are ignored
- [ ] Fill in `CLAUDE.md` (project name, tech stack, architecture, QA standards)
- [ ] Fill in `.claude/project.env` (`GH_REPO`, `GH_PROJECT_NUMBER`, `GH_PROJECT_ID`, all field/option IDs) — see `.claude/PORTING.md` §4 for the `gh` commands
- [ ] Verify the `repo:` and `project:` fields in `CLAUDE.md` are correct
- [ ] Verify `gh auth status` succeeds
- [ ] Run On-Call agent to initialise the GitHub repo (answers: visibility, branches, protection)
- [ ] Create your first GitHub Issue with `needs-grooming` label
- [ ] Run `/execute` and respond to any agent questions in the issue comments

### Azure DevOps Boards Mode
- [ ] Verify the ADO **organization, project, and Azure Repos repository already exist** (the playbook does not create them)
- [ ] Run `azdo-setup.sh --org … --project … --repo …` to verify the connection and emit the `AZ_*` env block
- [ ] Run `init-project.sh /path/to/project [qa-template] --azure`
- [ ] Open Claude Code in the project once and **accept the trust prompt** — until you do, the agents' guard hooks don't run and `settings.json` allow rules are ignored
- [ ] Fill in `CLAUDE.md` (project name, tech stack, architecture, QA standards, `azdo_*` block)
- [ ] Paste the `AZ_*` block from `azdo-setup.sh` into `.claude/project.env` — see `.claude/PORTING.md` §4-AZ
- [ ] Verify `az account show` succeeds and `az extension list | grep azure-devops` returns a hit
- [ ] If your project's process template is **not** Agile, set `AZ_STATE_NEW` / `AZ_STATE_ACTIVE` / `AZ_STATE_RESOLVED` / `AZ_STATE_CLOSED` in `.claude/project.env` (see `PORTING.md` §4-AZ c for per-process mappings)
- [ ] Run `init-azure-tracker.sh` to verify the connection (also runs at the end of `init-project.sh --azure`)
- [ ] Run On-Call agent to initialise git and add the ADO repo as `origin` (answers: branches)
- [ ] Create your first work item with `tracker_create_issue --state needs-grooming --role pm`
- [ ] Run `/execute` and respond to any agent questions in the work-item discussion
