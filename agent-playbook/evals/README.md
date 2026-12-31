# Evals

Measures whether a change to the playbook makes the team better or only noisier,
on real tasks of a real project. Each run installs **this checkout's** team into a
throwaway clone of the target project (`init-project.sh`, copy mode), runs the roles
headless, and checks the result with a script the agents never see.

`scripts/model_swap_bench.py` compares models on small, self-contained pricing tasks.
This compares two versions of the team on the whole pipeline.

## Tasks

The tasks are not in this repository: they name a project, its commits and its code.
Keep them next to that project and point `--tasks-dir` at the folder:

```
<tasks-dir>/<id>/task.json   id, kind ("pipeline" or "qa"), base commit, title, raw description,
                             expect (qa_verdict, bug_keywords, valid_findings), qa_fixture (QA tasks: the
                             groomed spec and implementation report the tester receives)
<tasks-dir>/<id>/check.py    hidden check: prints {"success": bool, "detail": str} as its last line
<tasks-dir>/<id>/setup.py    optional: prepares the base commit
<tasks-dir>/<id>/change.py   QA tasks: the change under review (a seeded bug or a healthy fix)
<tasks-dir>/<id>/oracle.py   optional: a reference fix, used to validate check.py
```

Task scripts can `import checklib` (this folder is on their `PYTHONPATH`): suite runs,
hidden tests, mutants, git helpers.

## The pipeline, as `/execute` runs it

Every role goes through the clone's `.claude/scripts/run_headless.py`, by name, with the
per-step ceilings of `STAGE_LIMITS` and `--model` (default opus) for every role except the
qa-reviewer, which keeps the model of its agent file. Exit codes are read like `/execute`
reads them: 5 (handoff refused), 6 (breaker), 7 (held), 1 (error) and a non-question 3
(blocked) stop the task; a question goes to the PM once, then the same role runs again.

- **Pipeline tasks**: PM grooming → QA writes the acceptance tests (Job 0) → SWE →
  qa-reviewer, then tester (up to 3 cycles, with the rework prompt and handoff patch) →
  PM acceptance → `acceptance.py finish` and `verify.py`. The technical writer is left out:
  it does not change the outcome and would only add cost.
- **QA tasks**: the change is left uncommitted, as a SWE leaves it, with the tracker at
  `ready-for-qa`; the qa-reviewer, then the tester give the verdict.

Where `/execute` asks a human, the runner answers for them: it approves the acceptance
tests as written (it commits them). The hidden check also runs after every SWE step, which
gives QA's false alarms (FAIL on a correct tree) and misses (PASS on a wrong one).

## Commands (from `agent-playbook/`)

```bash
make eval-dry-run TASKS=../../my-evals/tasks                          # plan and cost estimate, no model call
make eval SOURCE=../../my-project TASKS=../../my-evals/tasks OUT=evals/results/after.jsonl
make eval SOURCE=... TASKS=... REPS=1 EVAL_ARGS="--tasks q1 p2 --max-total-usd 5" OUT=evals/results/pilot.jsonl
make eval-report OUT=evals/results/after.jsonl
make eval-compare BEFORE=evals/results/before.jsonl AFTER=evals/results/after.jsonl
make eval-rescore TASKS=../../my-evals/tasks OUT=evals/results/before.jsonl     # writes before.rescored.jsonl, free
make test-evals                                                       # runner tests, fake launcher, free
EVAL_SOURCE=../../my-project EVAL_TASKS=../../my-evals/tasks make test-evals   # also: each check fails on the start and passes on the oracle
```

Useful flags (`EVAL_ARGS`): `--model`, `--max-total-usd` (stops the series between runs),
`--budget-scale`, `--venv` (the test tools; default `SOURCE/.venv`, linked as the clone's
`.venv`), `--resume` (after a claude.ai usage limit, exit 4), `--keep` (keep the clones).

## Safety

The clone has no git remote, and GitHub and Azure credentials are removed from the agents'
environment, so they cannot touch the real issues or push. The clone sits in a temporary
folder Claude Code has never trusted, so the project's allow rules are ignored; the runner
passes `--allowed-tools Bash Read Edit Write Glob Grep` instead, and the team's deny rules,
guards and write scopes still apply. Every step has a dollar and a turn ceiling.

## When a healthy task has a real flaw

A task meant to be healthy can hide a flaw of its own, such as a test that cites a
textbook value the book does not print. A QA that raises it is right. List the words
that name the flaw in `expect.valid_findings` (keyword groups, every group must match
the QA report or the tester's or PM's answer): such a flag then counts as a success, not a false
alarm (`justified_flag`). Score older result files again with `make eval-rescore`, so
both sides of a comparison use the same rules; the old values stay in `score_v1`.

## Reading the numbers

`report.py` gives mean ± standard deviation and min–max per task. A difference smaller
than the spread is not a result. With a Claude subscription, `total_cost_usd` is the
API-equivalent cost of the tokens, not an amount billed. Records cut by a usage limit, or
that crashed, are left out of the tables.

Comparing with results recorded by an older runner (which called `claude -p --agent`
directly): the cost and success columns are comparable; the newer records add
`exit_code`, `status`, `reasons`, `handoff_refusals`, `questions_to_pm` and `verify_ok`.
