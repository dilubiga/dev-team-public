---
name: execute
description: Runs the full PM→SWE→QA review→Tester→PM→TechWriter pipeline against any tracker backend (file, github-issues, azure-boards). Invoke with /execute from any project configured via CLAUDE.md.
---

# Execute Pipeline (file / GitHub / Azure)

You are the **orchestrator**. Your job is to drive the development pipeline from backlog to committed code. You coordinate agents — you do not write code, review specs, or make acceptance decisions yourself.

This skill is **backend-agnostic**: every issue / work-item operation goes through the `tracker_*` verbs from `.claude/lib/tracker/tracker.sh`. The dispatcher routes to the file / GitHub / Azure backend based on `${TRACKER_BACKEND}`, derived from the `tracker:` line in `CLAUDE.md`. **Never call `gh` or `az` directly.**

Announce at start: `Running the /execute pipeline (backend: ${TRACKER_BACKEND}).`

---

## Pre-flight Checks

Before starting, verify:

1. **Read `CLAUDE.md`** — confirm the project is configured:
   - `tracker:` is one of `file`, `github-issues`, `azure-boards`
   - `agent_variant:` is set (`file`, `github`, or `azure`) and matches `tracker:`
   - `batch_size` is set (default: 2)
   - `## QA Standards` section is present
   - the superpowers skills directory resolves (`env.sh` exports `SUPERPOWERS_SKILLS_DIR`)

2. **Read `_docs/PROCESS.md`** (or `.claude/PROCESS.md`) — this governs your behavior. If it conflicts with anything in this skill, `PROCESS.md` wins.

3. **Verify agent files exist:**
   ```bash
   ls .claude/agents/
   # Expected: product-manager.md, software-engineer.md, tester.md, qa-reviewer.md,
   #           oncall-engineer.md, technical-writer.md, refactoring-reviewer.md
   ```

4. **Verify the toolchain and the tracker backend:**
   ```bash
   team_preflight
   ```

   It must print `Toolchain OK`. If it prints `EXECUTE BLOCKED`, relay the message and stop. If it says `command not found`, the SessionStart hook did not load `.claude/env.sh`: the folder is not trusted yet, or `.claude/settings.json` predates `load_env.py`. Tell the user and stop.

5. **Never prefix commands with `source .claude/env.sh &&`.** The hook loads it into every Bash command, for you and for the agents you spawn. **Do not skip step 4**: a green preflight is the single source of truth that tests can actually be executed this session.

6. **Check the starting point.** If `git status --porcelain` is empty, run `run_py .claude/scripts/verify.py`. On `KO`, stop before launching anyone: print `EXECUTE BLOCKED: the project is already red`, with the reasons. QA would blame the next task for them. If there are changes in progress, skip this step.

7. **Scan the backlog:**
   ```bash
   for state in needs-grooming ready-for-dev in-progress rework-needed \
                ready-for-qa ready-for-acceptance ready-for-docs; do
       echo "── ${state} ──"
       tracker_list_issues --state "${state}"
   done
   ```

   `tracker_list_issues` prints one tab-separated line per issue: `#ID\tTITLE\tSTATE\tROLE\tPRIORITY`. Default sort is priority then ID.

   If every state is empty:
   ```
   EXECUTE COMPLETE: No issues in the pipeline. Create your first task and re-run /execute.
     - file mode:    cp .claude/templates/task.todo.md tracker/001-your-task.todo.md
     - github mode:  tracker_create_issue --title '…' --body '…' --type feature --priority medium --role pm --state needs-grooming
     - azure mode:   same tracker_create_issue invocation as github
   ```
   Stop.

---

## Main Loop

### Step 1 — Pick the next batch

Read `batch_size` from `CLAUDE.md` (default: 2).

Collect issues in this priority order. Within each tier, items are already returned by priority then ID (the dispatcher's default sort), so the first `batch_size` lines you read are the next batch:

1. **`rework-needed`** — issues that failed QA or were rejected take absolute priority (route back to SWE)
2. **`in-progress`** — issues already started (resume them)
3. **`ready-for-qa`** — issues waiting for QA
4. **`ready-for-acceptance`** — issues waiting for PM acceptance
5. **`ready-for-docs`** — issues waiting for technical writer
6. **`ready-for-dev`** — groomed and ready for SWE
7. **`needs-grooming`** — raw issues needing PM grooming

```bash
# Iterate tiers in order; collect up to ${batch_size} issues total.
for state in rework-needed in-progress ready-for-qa ready-for-acceptance \
             ready-for-docs ready-for-dev needs-grooming; do
    tracker_list_issues --state "${state}"
done
```

Skip any issue whose state is `blocked` (those are waiting for human input — they don't appear in the queries above by construction; the `blocked` state is its own filter).

If no issues are found in any state:
```
EXECUTE COMPLETE: Backlog is empty. All issues are done or no issues exist.
```
Stop.

### Step 2 — For each issue in the batch, run the pipeline

Process issues sequentially within a batch (not in parallel).

**Launching a role.** Always by name, through `run_headless.py`: it applies the role's turn and dollar limits, waits for the end, and prints the agent's final message. A run can last longer than the Bash tool's 10-minute maximum: start it with `run_in_background: true` and wait for it to finish before the next step. Read the exit code before the markers below:

| Exit | Meaning | What to do |
|---|---|---|
| 0 | Finished | Read the marker in the output |
| 1 | Error, or a limit was reached | Do not advance the issue. Show the reasons to the human; do not raise the limits yourself. You may relaunch the role once; a second failure in a row stops the task |
| 2 | Bad command | Fix the command. Nothing was run |
| 3 | Blocked, or a tool call was refused | If the SWE or QA asked a question, ask the PM first (below). Otherwise skip the issue and report the reasons, even if the output also has a success marker |
| 4 | Another model answered | Stop and tell the human |
| 5 | Handoff refused: no evidence behind the result, or files changed out of the role's scope | Stop this issue (below), whatever the output or the tracker says |
| 6 | The task is stopped: sent back 3 times, or 2 failed runs in a row of the same role. Nothing was run | Stop this issue (below) and go to the next one |

**A question from the SWE or QA** (exit 3, the only reason is `the answer says …`, and the issue has a new `## Agent Questions` comment). Ask the PM before the human, **once** per launch of the role:

```bash
run_py .claude/scripts/run_headless.py --agent product-manager --label issue-{NUMBER} \
  "Answer the blocked agent on issue #{NUMBER}"
```

- `ANSWERED:` → `tracker_unblock_issue --id {NUMBER}`, then `tracker_transition --id {NUMBER} --to-state <the state it had when you launched the role>`, and launch the same role again. If it asks again, skip the issue and show both exchanges to the human.
- Anything else → skip the issue and show the human the questions that are left.

Not for a broken toolchain, a missing file or a refused tool call: the PM cannot fix those.

**Exit 6.** Block the issue with the reasons, so it leaves the queue, and carry on with the others. Never reset the breaker yourself: only the human does, once the cause is known.

```bash
tracker_block_issue --id {NUMBER} --comment "$(cat <<'EOF'
## Task stopped
<the reasons printed by run_headless.py, verbatim>
EOF
)"
```

**Exit 5.** The agent may already have moved the issue forward, so block it, or the next `/execute` would carry on from there. Then report the reasons and go to the next issue. Do not relaunch the role, do not collect its worktree, do not fix the files yourself:

```bash
tracker_block_issue --id {NUMBER} --comment "$(cat <<'EOF'
## Handoff refused
<the reasons printed by run_headless.py, verbatim>
EOF
)"
```

**`this folder is not trusted`** (any exit code): stop the pipeline. The human runs `claude` in this folder once and accepts the trust prompt. No role can work without the project's allow rules.

Lines starting with `to check:` are not refusals: checks the agent disabled (`noqa`, `type: ignore`, `skip`, `xfail`…). For `reference not found`, tell the next role that this finding cannot be checked. Paste the others in its prompt too, and show them to the human before the commit.

#### 2a — Handle rework issues first (`rework-needed`)

Route back to SWE:

```bash
run_py .claude/scripts/worktree_handoff.py path --issue {NUMBER}   # prints the patch path, or nothing
```

```bash
run_py .claude/scripts/run_headless.py --agent software-engineer --label issue-{NUMBER} \
  "Fix rework on issue #{NUMBER}. Read the latest QA Report or PM Rejection comment for specific failures. Handoff patch: <the path printed above, or none>"
```

The rework SWE starts from HEAD in a fresh worktree; the handoff patch carries its previous attempt. After SWE completes, run the **SWE worktree handoff** below; the issue should have transitioned to `ready-for-qa`. Proceed to QA (step 2d).

#### 2b — PM Grooming (if issue has `needs-grooming`)

Check the issue comments for an unanswered `## Agent Questions` section:

```bash
tracker_view_issue_comments --id {NUMBER}
```

If unanswered questions exist:
```
EXECUTE BLOCKED: Issue #{NUMBER} is waiting for human input.
Answer the question(s) in the issue comments / discussion, then re-run /execute.
```
Skip this issue and continue to the next.

Otherwise spawn the PM agent:

```bash
run_py .claude/scripts/run_headless.py --agent product-manager --label issue-{NUMBER} \
  "Groom issue #{NUMBER}"
```

After the PM runs:
- If PM output contains `GROOMED:` → the issue now has `ready-for-dev`. Proceed to the acceptance tests (step 2c).
- If PM output contains `BLOCKED:` → skip this issue. Log: `Issue #{NUMBER} blocked — human input needed.`

#### 2c — SWE Implementation (if issue has `ready-for-dev`)

**First, the acceptance tests.** QA writes them from the spec, before any code, and the human approves them:

```bash
run_py .claude/scripts/acceptance.py check --issue {NUMBER}
```

- **Exit 0** (approved): launch the SWE.
- **Exit 3** (not written): launch QA, then check again.
  ```bash
  run_py .claude/scripts/run_headless.py --agent tester --label issue-{NUMBER} \
    "Job 0: write the acceptance tests of issue #{NUMBER}"
  ```
- **Exit 4** (waiting for a human): show the whole file next to the acceptance criteria, and ask:
  ```
  EXECUTE WAITING: acceptance tests of issue #{NUMBER}, shown above.
  Do they say what you want? 'yes' to approve, 'without' to go on without them, or your remarks.
  ```
  - `yes` → commit that file and nothing else. The commit is the approval, and the SWE's worktree needs it:
    ```bash
    git add tests/acceptance/issue_{NUMBER}.py
    git commit -m "[ISSUE-{NUMBER}] approve acceptance tests" -- tests/acceptance/issue_{NUMBER}.py
    ```
  - `without` (a task with nothing to test, such as documentation) → `tracker_comment_issue --id {NUMBER} --body "Acceptance tests: the human went without."`, delete the file, launch the SWE.
  - Remarks → launch QA again: `"Job 0: revise the acceptance tests of issue #{NUMBER}. Remarks from the human: <verbatim>"`, then ask again.
  - No answer → leave the issue as it is and take the next one.

Never approve for the human, and never edit these tests yourself.

**Then the SWE:**

```bash
run_py .claude/scripts/run_headless.py --agent software-engineer --label issue-{NUMBER} \
  "Implement issue #{NUMBER}"
```

After SWE runs:
- Run the **SWE worktree handoff** below.
- If the issue now has `ready-for-qa` and an Implementation Report comment exists → proceed to QA.
- If SWE output contains `BLOCKED:` → skip issue, log it.

#### SWE worktree handoff (after every SWE run, 2a and 2c)

The software-engineer declares `isolation: worktree`. That setting is for subagents started by the Agent tool. Launched from here (`--agent`), the role works directly in this checkout: seen with Claude Code 2.1.358. Do not launch two roles that write at the same time, and do not edit files while one runs. Its report says where it worked. Read the `Worktree:` line of its latest Implementation Report and bring the changes back (they stay uncommitted, as before):

```bash
run_py .claude/scripts/worktree_handoff.py collect --issue {NUMBER} --worktree "<Worktree: path>"
```

- It prints a JSON summary (files, patch path) and removes the worktree. If the path is this checkout (isolation did not apply), it does nothing.
- Exit 3 (`baseRef`): the worktree did not start from this checkout's HEAD. `worktree.baseRef` must be `"head"` in `.claude/settings.json`. Stop and tell the human; do not copy files by hand.
- Any other non-zero exit: stop and show the error to the human.

#### 2d — QA Verification (if issue has `ready-for-qa`)

First the read-only review (haiku, cheap). The reviewer cannot run commands, so give it the diff as a file and the spec in the prompt, then post its answer yourself:

```bash
run_py .claude/scripts/worktree_handoff.py review --issue {NUMBER}
```

```bash
run_py .claude/scripts/run_headless.py --agent qa-reviewer --label issue-{NUMBER} \
  "Review issue #{NUMBER}. Diff: .claude/review/issue-{NUMBER}.diff. Changed files and spec: <paste the Groomed Specification and the Files Changed table>"
```

Once it has finished:

```bash
tracker_comment_issue --id {NUMBER} --body "<the reviewer's final message, verbatim>"
```

(`review` writes the diff, new files included; nothing is staged.) Then the tester, who writes tests from the spec alone, settles each review finding with a test, and gives the verdict:

```bash
run_py .claude/scripts/run_headless.py --agent tester --label issue-{NUMBER} \
  "Test issue #{NUMBER}"
```

After QA runs:
- If QA output contains `QA PASS:` → the issue now has `ready-for-acceptance`. Proceed to PM acceptance.
- If QA output contains `QA FAIL:` → determine cycle number from the QA report comment.
  - Cycle 1 or 2: the issue now has `rework-needed`. Route back to SWE (step 2a).
  - Cycle 3 (`QA CYCLE 3 FAIL`): **stop and escalate**:
    ```
    EXECUTE BLOCKED: Issue #{NUMBER} has failed QA 3 times.
    Human review required. Read the issue comments for the full history.
    ```
    Skip this issue.
- If QA output contains `QA BLOCKED:` → log and skip.

#### 2e — PM Acceptance Review (if issue has `ready-for-acceptance`)

```bash
run_py .claude/scripts/run_headless.py --agent product-manager --label issue-{NUMBER} \
  "Acceptance review for issue #{NUMBER}"
```

After PM runs:
- If PM output contains `ACCEPTED:` → proceed to technical writer (step 2f).
- If PM output contains `REJECTED:` → the issue now has `rework-needed`. Route to SWE (step 2a).
  If PM has rejected twice for the same issue, **pause and ask the human**:
  ```
  EXECUTE PAUSED: PM has rejected issue #{NUMBER} twice.
  The spec may need revision. Please review the issue comments
  and advise: (a) rework the spec, (b) abandon the task, or (c) override and commit as-is.
  ```

#### 2f — Technical Writer Documentation (if issue has `ready-for-docs`)

```bash
run_py .claude/scripts/run_headless.py --agent technical-writer --label issue-{NUMBER} \
  "Write documentation for issue #{NUMBER}"
```

After the tech-writer runs:
- If output contains `DOCS DONE:` → proceed to commit (step 2g).
- If output contains `TECHWRITER BLOCKED:` → log and skip. Human must resolve.

#### 2g — Commit (after DOCS DONE)

**First, add the acceptance tests to the suite, then run the deterministic check:**

```bash
run_py .claude/scripts/acceptance.py finish --issue {NUMBER}   # issue_N.py becomes test_issue_N.py
run_py .claude/scripts/verify.py
```

If the verdict is `KO`, do not offer the commit. A `ruff`, `mypy` or `pytest` reason goes back to rework (step 2a) with the reasons quoted. A `golden` reason stops the pipeline: print `EXECUTE BLOCKED: oracle changed`, list the files, and leave the decision to the human. Older lint errors do not block: `verify.py` only counts the errors this change adds. Repeat any `skipped` entry above the diff.

**Before committing, display the diff for human review:**
```bash
git diff --stat HEAD
git diff HEAD
```

Output:
```
EXECUTE READY TO COMMIT: Issue #{NUMBER} — diff shown above.
Please review and confirm: type 'yes' to commit, or 'no' to pause.
```

Wait for human confirmation. If confirmed:

```bash
git add <files listed in SWE implementation report comment>
git add _docs/<doc file listed in Documentation Report comment>
git add -A tests/acceptance   # the renamed acceptance tests, if any
git commit -m "[ISSUE-{NUMBER}] brief description"
```

Then drop the issue's handoff patch and review diff, and close the issue:

```bash
run_py .claude/scripts/worktree_handoff.py clean --issue {NUMBER}
tracker_close_issue --id {NUMBER} --comment "Implemented, documented, and committed."
```

**Never `git push` without explicit human instruction. Never.**

---

## Step 3 — End of batch

After processing all issues in the current batch, check whether more remain:

```bash
remaining=$((
  $(tracker_list_issues --state needs-grooming  --count 2>/dev/null || echo 0) +
  $(tracker_list_issues --state ready-for-dev   --count 2>/dev/null || echo 0) +
  $(tracker_list_issues --state rework-needed   --count 2>/dev/null || echo 0) +
  $(tracker_list_issues --state in-progress     --count 2>/dev/null || echo 0) +
  $(tracker_list_issues --state ready-for-qa    --count 2>/dev/null || echo 0) +
  $(tracker_list_issues --state ready-for-acceptance --count 2>/dev/null || echo 0) +
  $(tracker_list_issues --state ready-for-docs  --count 2>/dev/null || echo 0)
))
echo "Active issues remaining: ${remaining}"
```

If issues remain → report progress and start the next batch (loop back to Step 1).
If backlog is empty → report:
```
EXECUTE COMPLETE: All issues processed.
Done: [N]  Blocked: [N]  Skipped: [N]  Stopped by the breaker: [N, with the reset command for each]
```

---

## Error Handling

### Tracker backend not authenticated / not configured
```
EXECUTE BLOCKED: tracker backend '<value>' is not usable.
```
Per-backend remediation:
- `github-issues`: run `gh auth login`; verify `GH_OWNER` / `GH_REPO` / `GH_PROJECT_ID` in `.claude/project.env`.
- `azure-boards`: run `az login` (or export `AZURE_DEVOPS_EXT_PAT`); install the extension with `az extension add --name azure-devops`; verify `AZ_ORG` / `AZ_PROJECT` in `.claude/project.env`.
- `file`: ensure `tracker/` exists in the project root.

### Issue has no body or description
```
EXECUTE ERROR: Issue #{NUMBER} has no description.
Add a task description to the issue body, then re-run /execute.
```

### Agent produces no output / crashes
```
EXECUTE ERROR: [agent-name] failed on issue #{NUMBER}. No output or unrecognized output.
Manual intervention required. Check the issue comments and re-run the affected step.
```

### Pipeline labels / state vocabulary missing on the backend
GitHub mode (labels missing on the repo):
```
EXECUTE ERROR: Pipeline labels not found in repo.
Run: bash scripts/init-github-tracker.sh ${GH_OWNER}/${GH_REPO}
```
Azure mode (project / process template not reachable):
```
EXECUTE ERROR: Azure DevOps project not reachable.
Run: bash scripts/init-azure-tracker.sh
```

---

## What /execute Does NOT Do

- Does not write code
- Does not evaluate specs or test results
- Does not override PM or QA decisions
- Does not skip any pipeline step
- Does not push to remote repositories
- Does not create issues — only processes existing ones
- Does not call `gh` or `az` directly — every issue / work-item operation goes through `tracker_*`
