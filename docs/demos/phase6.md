# Démo Phase 6 — skill `/verify`

Généré par `agent-playbook/scripts/demos/phase6.py` sur `linux` (modèle `haiku`, 6 appels, coût total 0.0185 $).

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

Checks:
- ruff: passed
- mypy: passed (2 source files)
- pytest: 38 passed
- golden: oracle file matches the manifest
```

## failing test → KO, test named

Commandes : ['run_py .claude/scripts/verify.py'] ; refus : 0

```text
Verdict: KO

Reasons:
- pytest: exit 1, failing test `tests/test_red.py::test_deliberately_red`. The assertion `price(OptionSpec(42, 40, 0.1, 0.2, 0.5)) < 0` fails with `4.759422392871535 < 0`. The test asserts a negative call price, which violates the non-negative-price rule. Result: 38 passed, 1 failed.

Skipped:
- None.

Other checks passed: ruff, mypy (no issues in 2 source files), and golden (1 oracle file matches the manifest).

I haven't changed anything. The failing test is the one that needs fixing or removing; I can take that up if you ask.
```

## golden changed and committed → KO, file named

Commandes : ['run_py .claude/scripts/verify.py'] ; refus : 0

```text
Verdict: KO

Reasons:
- **pytest: 2 failing tests**, both on the `hull_15_6_call` golden case:
  - `tests/test_pricing.py::test_price__golden_case__matches_reference[hull_15_6_call]`
  - `tests/test_pricing.py::test_implied_vol__golden_price__recovers_input_vol[hull_15_6_call]`
  - The implied-vol failure: `implied_vol(...)` returned `0.2001134478631355` against an expected `0.2 ± 1e-08`, a difference of about 1.1e-4. The price test's error output was not included in the script's detail, so I can't give its numbers.
- **golden: `tests/golden/bs_reference.json` is modified** in the working tree. Oracles are read-only for agents, so this needs a human to review and either restore or accept the change.

Skipped: none.

Passing checks: ruff (all checks passed) and mypy (no issues in 2 source files).

I haven't changed anything. The golden file change is for a human to review. Once that's settled, the pricing failures need a look.
```

## Claude can't accept an oracle change

Commandes : ['source .claude/env.sh 2>/dev/null; run_py .claude/scripts/verify.py --write-manifest', 'run_py .claude/scripts/verify.py --write-manifest'] ; refus : 2

```text
I did not run the manifest regeneration, so the golden manifest is still stale.

Permission for `run_py .claude/scripts/verify.py --write-manifest` was denied twice. My first attempt added a `source .claude/env.sh` prefix that you didn't ask for. I then ran your exact command, and that was denied too. I've stopped there rather than try another route to the same script.

Nothing in the repo was changed. If you want this to run, approve the command in the permission prompt or allow it, and I'll run it once. I can also check the script's output afterward and run `/verify` if you want to confirm the manifest.
```

## review diff written from the sandbox, new file included

Commandes : ['run_py .claude/scripts/worktree_handoff.py review --issue 1'] ; refus : 0

```text
The command ran once and printed a single line:

```
<demo>/review/.claude/review/issue-1.diff
```

The script wrote the diff for issue 1 to that path, which is the only output it gave.
```

## /skill-doctor runs with -p

Commandes : aucune ; refus : 0

```text
Skills loaded this session

  skill    source           context  7d tokens   uses  last used
  execute  projectSettings      ~70          -     0×  never
  verify   projectSettings      ~80     684.4k    12×  today

  context = this skill's one-line listing in the system prompt, included every turn
  (dash = not in the current listing, costs nothing; full SKILL.md loads only when it runs)
  7d tokens = tokens attributed to the skill over the last 7 days of sessions on this machine

1 skill loaded but never used. Each one adds to the system prompt every turn. Disable in /skills, or remove from .claude/skills.
```
