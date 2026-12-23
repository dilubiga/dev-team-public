# Snowflake Support for the Dev Team — Design

**Date:** 2026-12-09 · **Status:** Draft, awaiting review · **Depends on:** Phase 1a guardrails (`hooks/guard_bash.py`)

## Decisions already made (by the ideator)

| Question | Answer |
|---|---|
| Transformation style | **Plain SQL** (no dbt) |
| Agents in production | **Never.** Not read, not write. Production deploys are a human-triggered CI job. |
| Python in Snowflake | **Yes — Snowpark** (stored procedures / UDFs) alongside SQL |
| Other languages | Not now |

## Goals

1. The team (PM → SWE → QA → PM → TW) can deliver Snowflake work — schema changes, views, tasks, Snowpark procedures — with the same discipline it applies to Python.
2. **Production is unreachable by construction**, not by instruction.
3. QA verifies against realistic data without risk or meaningful cost.
4. No new agent role: Snowflake knowledge loads only on Snowflake tasks.

## Non-goals

- dbt, Airflow or orchestration design.
- Production deployment tooling beyond a documented CI job the human triggers.
- Data-quality monitoring of production.

---

## 1. Safety model — three layers, strongest first

| Layer | Mechanism | Stops |
|---|---|---|
| **1. Snowflake RBAC** (the real guarantee) | Agents authenticate as `AGENT_DEV_USER` with role `AGENT_DEV_ROLE`, which has **zero grants** on production databases and no account-level privileges (no `CREATE USER/ROLE`, no `MANAGE GRANTS`). | Anything touching prod, privilege escalation — even if every other layer fails. |
| **2. `sf_*` verbs** | All Snowflake access goes through `lib/snowflake/sf.sh` verbs that pin the connection, role, warehouse, query tag and the task's clone database. | Wrong connection, wrong database, untagged/expensive queries. |
| **3. Guard hook** | `guard_bash.py` denies raw `snow`, `snowsql` and `schemachange` for all agents (same pattern as raw `gh`/`az`). | Bypassing layer 2 by accident. |

Layer 3 is a seatbelt; layer 1 is the wall. The design must stay safe if layers 2 and 3 are deleted.

**Cost guardrails** (also enforced in Snowflake, not in prompts):
- Dedicated `AGENT_WH`, XSMALL, `AUTO_SUSPEND = 60`.
- A resource monitor on `AGENT_WH` with a monthly credit quota → `SUSPEND` at 100%.
- `STATEMENT_TIMEOUT_IN_SECONDS` set on `AGENT_DEV_USER` (default 600).
- Every session sets `QUERY_TAG = 'agent:<role>:task:<id>'`, so spend is attributable per task in `QUERY_HISTORY`.

## 2. Environments and the per-task clone

```
PROD_DB ──(human CI only)──▶ deploy
DEV_DB  ◀─ periodic masked refresh from prod (human/admin job, out of scope)
   │
   ├─ zero-copy CLONE ─▶ DEV_T<id>       SWE works here for task <id>
   └─ zero-copy CLONE ─▶ DEV_T<id>_QA    QA's fresh clone: replays ALL pending migrations
                                          from scratch to prove they apply cleanly
```

- **SWE** clones `DEV_DB` → `DEV_T<id>` at task start (`sf_clone_create`) and develops there.
- **QA** never reuses the SWE clone. It creates `DEV_T<id>_QA` from `DEV_DB`, runs the migrations from the branch (`sf_migrate`), then runs the tests. This proves the migrations are replayable, not just that the SWE's hand-tweaked clone happens to work.
- Clones are dropped on PM acceptance (`sf_clone_drop`). A janitor verb (`sf_clone_gc --older-than 7d`) drops orphans. `AGENT_DEV_ROLE` owns only the clones it creates, so it can't drop anything else.
- Zero-copy clones cost storage only for changed micro-partitions; a task's clone is typically near-free.

**PII:** clones inherit `DEV_DB`. If `DEV_DB` contains unmasked PII, agents will see it. Prerequisite: `DEV_DB` is masked or synthetic (masking policies or a masked refresh). This is an admin decision, flagged in setup.

## 3. Repository layout (in the target project)

```
<project>/
├── migrations/                     ← schemachange layout (plain SQL)
│   ├── V1.0.0__create_orders.sql   ← versioned, run once, in order
│   ├── R__vw_daily_revenue.sql     ← repeatable: re-run when contents change
│   └── A__grants.sql               ← always run last
├── snowpark/                       ← Snowpark Python
│   ├── snowflake.yml               ← Snowflake CLI project definition (procs/UDFs)
│   ├── src/<package>/…             ← handler code
│   └── tests/                      ← pytest, Snowpark local-testing mode
├── tests/sql/                      ← SQL assertion tests (see §6)
├── .sqlfluff                       ← dialect = snowflake, project style
└── .claude/lib/snowflake/sf.sh     ← verbs (deployed by init-project.sh)
```

**Migration runner: `schemachange`** (recommended). Plain SQL files, Snowflake-specific, Python-installable, has a change-history table and `--dry-run`. The alternative, a home-grown runner over `snow sql -f`, means owning ordering, history and idempotency ourselves. **Open decision D1.**

## 4. Toolchain (`env.sh`)

New bindings, resolved like the existing Python ones, and checked by `check_toolchain` only when `CLAUDE.md` declares `stack: snowflake`:

| Var | Tool | Used by |
|---|---|---|
| `${SQLFLUFF}` | `sqlfluff` (`--dialect snowflake`) | SWE (fix), QA (lint gate), CI |
| `${SNOW}` | Snowflake CLI (`snow`) | `sf_*` verbs only |
| `${SCHEMACHANGE}` | `schemachange` | `sf_migrate` only |
| `${PYTEST}` | existing | Snowpark unit tests |

Python packages: `snowflake-cli`, `schemachange`, `sqlfluff`, `snowflake-snowpark-python`. Python version pinned to one Snowpark supports (**open decision D3**).

**Connection config** lives outside the repo in `~/.snowflake/config.toml`:

```toml
[connections.agent_dev]
account = "<org>-<account>"
user = "AGENT_DEV_USER"
role = "AGENT_DEV_ROLE"
warehouse = "AGENT_WH"
authenticator = "SNOWFLAKE_JWT"
private_key_file = "~/.snowflake/keys/agent_dev.p8"
```

Key-pair auth only, no passwords. `project.env` holds only the *name* `SF_CONNECTION=agent_dev`. `settings.json` gains deny rules for `Read(~/.snowflake/**)`.

## 5. The `sf_*` verbs (`lib/snowflake/sf.sh`)

Mirrors the tracker pattern: one sourced library, small verbs, bats-tested against a stub `snow`.

| Verb | Does |
|---|---|
| `sf_whoami` | Preflight: connects, asserts `CURRENT_ROLE() = AGENT_DEV_ROLE` and that the role has no grants on any `PROD*` database. Refuses to continue otherwise. |
| `sf_clone_create --task N [--qa]` | `CREATE DATABASE DEV_T<N>[_QA] CLONE DEV_DB` (idempotent). |
| `sf_clone_drop --task N [--qa]` | Drops only `DEV_T*` databases. |
| `sf_clone_gc --older-than 7d` | Drops orphaned `DEV_T*` clones. |
| `sf_migrate --task N [--qa] [--dry-run]` | Runs schemachange against the task clone. |
| `sf_sql --task N (-q SQL \| -f FILE)` | Runs SQL in the task clone with the query tag set. Refuses statements naming any database other than the task clone. |
| `sf_test --task N [--qa]` | Runs `tests/sql/` assertions + Snowpark pytest against the clone. |
| `sf_snowpark_deploy --task N` | `snow snowpark build && deploy` into the clone (never elsewhere). |

Every verb pins `--connection ${SF_CONNECTION}`, sets the database explicitly, and sets the query tag from the task id and the calling agent (each agent exports `SF_AGENT=<its role>` in its preflight; verbs refuse to run without it).

## 6. How QA tests SQL

No dbt, so tests are plain SQL **assertions that must return zero rows**:

```sql
-- tests/sql/orders__no_duplicate_ids.sql
SELECT order_id, COUNT(*) FROM orders GROUP BY 1 HAVING COUNT(*) > 1;
```

`sf_test` runs every file and fails on any returned row, reporting the file and the first rows. Plus:
- **Migration replay** on the fresh `_QA` clone (§2), with `--dry-run` first.
- **Idempotency:** run the repeatable (`R__`) migrations twice; the second run must be a no-op.
- **Reconciliation:** row counts and key sums before/after, for transformations that claim to preserve data.
- **Snowpark:** pytest in local-testing mode for logic; one integration test per procedure on the clone.
- **Lint:** `sqlfluff lint` clean on changed files.

## 7. QA standards template — `templates/qa-standards/snowflake.md`

Highlights (the full template is part of implementation):
- Versioned migrations are append-only. Never edit a `V*` file that has been applied anywhere.
- DDL is idempotent where Snowflake allows it (`CREATE OR ALTER`, `IF NOT EXISTS`).
- No `SELECT *` in views or production queries; explicit column lists and casts.
- Every new table states clustering intent (or "none, < N GB") and a retention / time-travel setting.
- Grants live in `A__grants.sql`, never inline; no grants to `PUBLIC`.
- Masking/row-access policies are reviewed for any column tagged PII.
- Snowpark handlers are pure functions over DataFrames where possible; no `collect()` on unbounded data.
- Cost: no query in tests runs longer than 60 s on XSMALL without a note in the QA report.

## 8. How the team learns Snowflake — a skill, not a new agent

`skills/snowflake/SKILL.md`, deployed to `.claude/skills/snowflake/` (the current skills location), plus reference files the agent reads only when needed (`references/migrations.md`, `references/snowpark.md`, `references/testing.md`).

- **SWE, QA, TW** bodies gain one line each: "If `CLAUDE.md` says `stack: snowflake`, load the `snowflake` skill before starting."
- **PM** grooming template gains a "Snowflake objects touched" section, so scope is explicit.
- **TW** writes a data dictionary entry (`_docs/data/<object>.md`) for every new table or view.
- **Copilot:** the chatmode build inlines the skill, like superpowers skills.

## 9. Guard hook additions (extends Phase 1a)

- Deny raw `snow`, `snowsql`, `schemachange` for **every** role, on-call included. On-call fixes CI, not data; Snowflake admin is a human job.
- Allow `sf_*` verbs.
- Tests: the same table-driven style as `hooks/tests/test_guard_bash.py`.

## 10. CI

- **Every PR (no Snowflake credentials needed):** `sqlfluff lint`, Snowpark unit tests in local-testing mode, schemachange `--dry-run` parse check.
- **Optional integration job:** a separate `CI_DEV_USER` (key in GitHub Actions secrets, same no-prod RBAC) clones `DEV_DB`, replays migrations, runs `sf_test`, drops the clone.
- **Production deploy:** a separate workflow, `workflow_dispatch` only, protected environment with required reviewer (the human), its own `DEPLOY_USER`. Agents can't trigger it: the guard denies direct `gh`, and team permissions ask before `gh` for everyone else.

## 11. One-time Snowflake setup (human / admin)

`templates/snowflake/bootstrap.sql`, run once by an admin, never by an agent:
1. `AGENT_DEV_ROLE`: `CREATE DATABASE` on account (for clones) + usage on `DEV_DB` + `AGENT_WH`. **Nothing on prod.**
2. `AGENT_WH` (XSMALL, auto-suspend 60) + resource monitor.
3. `AGENT_DEV_USER` (key-pair, `DEFAULT_ROLE = AGENT_DEV_ROLE`, statement timeout).
4. Verification queries the admin runs and pastes into the setup checklist.

Note: account-level `CREATE DATABASE` is broader than ideal. **Open decision D2:** alternatively, pre-create a pool database and clone *schemas* (`CREATE SCHEMA … CLONE`), which needs only schema-level privileges.

---

## Implementation phases

| Phase | Deliverable | Verifiable by |
|---|---|---|
| **S0** | `bootstrap.sql` + admin checklist; this spec reviewed | Admin runs it; `sf_whoami` passes |
| **S1** | Toolchain: `env.sh` bindings, `stack:` in `CLAUDE.md`, `.sqlfluff`, `snowflake.yml` and `migrations/` templates | `check_toolchain` green on a sample project |
| **S2** | `lib/snowflake/sf.sh` verbs | bats suite against a stub `snow` / `schemachange` |
| **S3** | Guard rules for raw `snow` / `snowsql` / `schemachange` | pytest cases in `hooks/tests/` |
| **S4** | QA standards template, `snowflake` skill, agent-body lines, PM grooming section | Build check; a groomed sample task |
| **S5** | CI templates (lint/unit, optional integration, manual prod deploy) | Workflow runs on a sample repo |
| **S6** | End-to-end dry run: one migration + one Snowpark proc through the whole pipeline on a real dev account | Ideator review |

S2–S4 need no Snowflake account (stubs and local-testing mode). S0 and S6 do.

## Open decisions

- **D1** — schemachange vs. a home-grown runner. *Recommendation: schemachange.*
- **D2** — database-level clones (needs account `CREATE DATABASE`) vs. schema-level clones in a pool database. *Recommendation: database-level if the admin agrees; it's simpler and isolates better.*
- **D3** — Python version for Snowpark. *Recommendation: the newest one Snowpark currently supports; verify at S1.*
- **D4** — Is `DEV_DB` masked or synthetic today? If not, that's a prerequisite before agents get access.
