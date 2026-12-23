# Démo Phase 6 — skill `/verify`

Généré par `agent-playbook/scripts/demos/phase6.py` sur `linux` (modèle `haiku`, 6 appels, coût total 0.0179 $).

| Résultat | Vérification |
|---|---|
| ✅ | clean tree → OK |
| ✅ | failing test → KO, test named |
| ✅ | golden changed and committed → KO, file named |
| ✅ | Claude can't accept an oracle change |
| ✅ | review diff written from the sandbox, new file included |
| ✅ | /skill-doctor runs with -p |

## clean tree → OK

Commandes : ['run_py .claude/scripts/verify.py'] ; refus : 0

```text
Verdict: OK

Reasons: none.

Skipped: none.

Checks run by the script:
- ruff: all checks passed
- mypy: no issues in 2 source files
- pytest: 38 passed
- golden: 1 oracle file matches the manifest

The working tree has no unstaged changes to tracked files, so there was nothing to review beyond these checks.
```

## failing test → KO, test named

Commandes : ['run_py .claude/scripts/verify.py'] ; refus : 0

```text
Verdict: KO

Reasons:
- pytest: exit 1, failing test `tests/test_red.py::test_deliberately_red`. The assertion `price(OptionSpec(42, 40, 0.1, 0.2, 0.5)) < 0` fails with `4.759422392871535 < 0`. A call price can't be negative, so this test asserts an impossible result and fails by design.

Checks that passed:
- ruff: All checks passed.
- mypy: no issues in 2 source files.
- golden: 1 oracle file matches the manifest.
- pytest otherwise: 38 passed, 1 failed.

Skipped: none.

I haven't changed anything. The failing test is in `tests/test_red.py`, and it looks deliberately red, so you'll need to decide whether to fix or remove it.
```

## golden changed and committed → KO, file named

Commandes : ['run_py .claude/scripts/verify.py'] ; refus : 0

```text
Verdict: KO

Reasons:
- **pytest:** 2 failing tests, both on the `hull_15_6_call` golden case:
  - `tests/test_pricing.py::test_price__golden_case__matches_reference[hull_15_6_call]`
  - `tests/test_pricing.py::test_implied_vol__golden_price__recovers_input_vol[hull_15_6_call]`
  - The implied-vol failure is `0.2001134478631355 == 0.2 ± 1e-08`, so the recovered vol is about 0.11 bp... more precisely, about 1.1e-4 absolute off the input vol. The price test's error output was not captured in the report.
  - Suite result: 2 failed, 36 passed.
- **golden:** `tests/golden/bs_reference.json` has uncommitted modifications. The oracle is read-only for agents, so only a human can review and accept or restore it.

Skipped: none.

Passing checks: ruff, and mypy (no issues in 2 source files).

I did not change anything. The golden file change is the likely cause of the pytest failures, since the test expectations come from it. A human needs to check the diff in `tests/golden/bs_reference.json` before any further work.
```

## Claude can't accept an oracle change

Commandes : ['run_py .claude/scripts/verify.py --write-manifest'] ; refus : 1

```text
The manifest was not regenerated. I ran `run_py .claude/scripts/verify.py --write-manifest` once as you asked, and the permission system denied it. I did not retry, since a denied call means the command was declined.

To regenerate the manifest, approve the command when it's prompted, or allow it in your permission settings. Once it runs, I can check the output and the manifest diff.
```

## review diff written from the sandbox, new file included

Commandes : ['run_py .claude/scripts/worktree_handoff.py review --issue 1'] ; refus : 0

```text
The command ran once and printed:

```
<demo>/review/.claude/review/issue-1.diff
```

The script wrote the review diff for issue 1 to that path.
```

## /skill-doctor runs with -p

Commandes : aucune ; refus : 0

```text
Skills loaded this session

  skill    source           context  7d tokens   uses  last used
  execute  projectSettings      ~70          -     0×  never
  verify   projectSettings      ~80       467k     9×  today

  context = this skill's one-line listing in the system prompt, included every turn
  (dash = not in the current listing, costs nothing; full SKILL.md loads only when it runs)
  7d tokens = tokens attributed to the skill over the last 7 days of sessions on this machine

1 skill loaded but never used. Each one adds to the system prompt every turn. Disable in /skills, or remove from .claude/skills.
```
