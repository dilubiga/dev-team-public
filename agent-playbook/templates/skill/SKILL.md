---
name: your-skill
description: Reference template for new skills. It lives outside skills/, so neither the plugin nor init-project.sh exposes it.
---

# Skill Template

Copy this directory (`agent-playbook/templates/skill/`) to `agent-playbook/skills/<your-skill>/` and edit. Then:

1. Update the YAML frontmatter (`name:` and `description:`).
2. Replace the body below with the skill's actual logic.
3. Run `bash agent-playbook/scripts/init-project.sh /path/to/test-project quant-finance` and confirm the skill is copied to `.claude/skills/<your-skill>/SKILL.md`.
4. Invoke it from Claude Code with `/<your-skill>`.

The plugin serves it as `/dev-team:<your-skill>`; a project with copied files gets `/<your-skill>`. Scripts of the team are called by name, `dev_team <script>.py`, never by path.

---

## When to use

State the trigger plainly. Example: "Invoke when the user types `/foo` from any project where `tracker:` is set."

If the skill is meant to be invoked by another skill (e.g. as a sub-routine), say so — and reference the parent.

---

## Pre-flight checks

Every pipeline-driving skill should:

1. Check in `CLAUDE.md` (already in your context) the configuration the skill depends on (tracker mode, batch_size, QA standards, skills path).
2. Run `team_preflight`: it checks the toolchain and the tracker backend, and prints what to fix. The project env is already loaded by the SessionStart hook; never write `source … &&`.

See [`skills/execute/SKILL.md`](../../skills/execute/SKILL.md) for a fully worked example.

---

## Workflow

Number the steps. Each step:

- States the trigger condition (`if issue has X`, `after PM accept`, etc.).
- Gives the exact command(s) to run, using `tracker_*` for any tracker interaction (never raw `gh` or `az`).
- Defines the success / failure / blocked output strings the orchestrator can match on.

Example:

### Step 1 — Probe state

```bash
tracker_view_issue --id {NUMBER}
```

### Step 2 — Take action

```bash
tracker_transition --id {NUMBER} --to-state in-progress --to-role <role>
```

If the transition fails:
```
SKILL BLOCKED: tracker transition failed for issue #{NUMBER}.
```

---

## Error handling

List the failure modes the orchestrator (or the user) needs to recognise, and the message to print for each. Prefer `EXECUTE BLOCKED:` / `EXECUTE ERROR:` / `EXECUTE COMPLETE:` style markers so other skills can grep for them.

---

## What this skill does NOT do

A short list of out-of-scope actions, mirroring the discipline of `skills/execute/SKILL.md`. This is the most useful section for a future reader trying to understand the skill's blast radius.
