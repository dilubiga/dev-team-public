---
name: verify
description: Checks the working tree before a commit (ruff, mypy, pytest, oracle integrity) and returns an OK or KO verdict with reasons. Use before committing, before asking for acceptance, or when asked whether the code is ready.
allowed-tools: Bash(run_py .claude/scripts/verify.py), Bash(git diff *)
---

# Verify

Unstaged changes to tracked files (may be empty):

!`git diff --stat`

## Steps

1. Run this command once, exactly as written:
   ```bash
   run_py .claude/scripts/verify.py
   ```
   It prints JSON and exits 1 when the verdict is KO. That exit code is a result, not a tool failure.
2. Report, in this order:
   - `Verdict: OK` or `Verdict: KO`, copied from the `verdict` field.
   - Every entry of `reasons`, with the failing test, file or rule named.
   - Every entry of `skipped`: a skipped check did not pass, it did not run.
3. Stop there. Do not fix anything unless the user asks.

The verdict comes from the script only. If the command cannot run, answer `Verdict: KO` with the error; never judge from reading the code. If `golden` is KO, report the files and stop: only a human accepts an oracle change.
