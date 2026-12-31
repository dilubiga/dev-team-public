#!/usr/bin/env python3
"""Measure the dev team on real tasks of a target project, before and after a change.

Each task runs in a throwaway clone of the target repo, with the team from
*this* checkout installed into it (``init-project.sh``, copy mode), so the same
command measures the team before and after a change to the playbook.

Every role is launched the way ``/execute`` launches it: by name, through the
clone's ``.claude/scripts/run_headless.py``. Its exit code is read like
``/execute`` reads it (handoff refused, breaker, blocked...). The runner waits
for each step to finish before starting the next one, and plays the human where
``/execute`` would ask one: it approves the acceptance tests as written.

The tasks are not in this repository: they name a private project. Point
``--tasks-dir`` at a folder of ``<id>/task.json`` (with ``check.py`` and,
optionally, ``setup.py`` and ``change.py``). See README.md.

Results are appended as JSON lines (one line per task repetition) and
summarised with ``report.py``.

Usage (from agent-playbook/):
    python evals/run_eval.py --source ../my-project --tasks-dir ../my-evals/tasks \\
        --reps 3 --out evals/results/after.jsonl
    python evals/run_eval.py --tasks-dir ... --dry-run     # cost estimate, no model calls
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

EVALS_DIR = Path(__file__).resolve().parent
PLAYBOOK_ROOT = EVALS_DIR.parent
ISSUE = 1  # the task is issue #001 in the clone's file tracker
LABEL = f"issue-{ISSUE}"

# Per-step ceilings, the same as the baseline so the numbers stay comparable.
# A step that hits its ceiling stops and is recorded as such.
STAGE_LIMITS: dict[str, dict[str, float]] = {
    "product-manager": {"budget_usd": 2.0, "max_turns": 60},
    "software-engineer": {"budget_usd": 6.0, "max_turns": 120},
    "tester": {"budget_usd": 3.0, "max_turns": 80},
    "qa-reviewer": {"budget_usd": 1.0, "max_turns": 20},
}
# Roles that keep the model of their agent file: the cheap reviewer is a design
# choice of the team, so --model does not override it.
OWN_MODEL = frozenset({"qa-reviewer"})

# Rough expected spend per step, used only by --dry-run.
STAGE_ESTIMATE_USD = {"product-manager": 0.8, "software-engineer": 3.0, "tester": 1.5, "qa-reviewer": 0.1}

MAX_QA_CYCLES = 3
VERDICT_RE = re.compile(r"Overall Verdict:\s*\**\s*(PASS|FAIL)", re.IGNORECASE)
STAGE_MARKERS = (
    "GROOMED",
    "ACCEPTED:",
    "REJECTED:",
    "BLOCKED",
    "SWE COMPLETE",
    "ACCEPTANCE TESTS READY",
    "ANSWERED:",
)
# claude.ai plan limit, e.g. "You've hit your 5-hour limit · resets 3:30am".
USAGE_LIMIT_RE = re.compile(r"hit your [\w -]*limit|usage limit reached", re.IGNORECASE)
PM_TRACKER_RE = re.compile(r"PM Acceptance: (APPROVED|ACCEPTED|REJECTED)")
QA_MARKER_RE = re.compile(r"QA (CYCLE \d+ FAIL|PASS|FAIL|BLOCKED)")
WORKTREE_RE = re.compile(r"^Worktree:\s*`?([^`\n]+?)`?\s*$", re.MULTILINE)
QUESTION_REASON = "the answer says"
# run_headless.py exit codes (its docstring).
EXIT_OUTCOME = {1: "error", 3: "blocked", 4: "wrong-model", 5: "handoff-refused", 6: "breaker-stopped", 7: "held"}


@dataclass(frozen=True)
class Task:
    """One eval task, loaded from ``<tasks-dir>/<id>/task.json``."""

    id: str
    kind: str  # "pipeline" (PM → QA tests → SWE → QA → PM) or "qa" (QA only)
    base: str
    title: str
    raw: str
    expect: dict[str, Any]
    directory: Path
    qa_fixture: str = ""

    @property
    def slug(self) -> str:
        return re.sub(r"[^a-z0-9]+", "-", self.title.lower()).strip("-")[:40]


@dataclass
class Config:
    """Runner settings shared by every step."""

    model: str = "opus"
    allowed_tools: list[str] = field(default_factory=lambda: ["Bash", "Read", "Edit", "Write", "Glob", "Grep"])
    stage_timeout_s: int = 3600
    budget_scale: float = 1.0
    launcher: Path | None = None  # default: the clone's .claude/scripts/run_headless.py
    venv: Path | None = None  # linked as the clone's .venv (env.sh uses it first)


def load_tasks(tasks_dir: Path, selected: list[str] | None = None) -> list[Task]:
    """Load task definitions, optionally filtered by id."""
    tasks: list[Task] = []
    for path in sorted(tasks_dir.glob("*/task.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        task = Task(
            id=data["id"],
            kind=data["kind"],
            base=data["base"],
            title=data["title"],
            raw=data["raw"],
            expect=data.get("expect", {}),
            directory=path.parent,
            qa_fixture=data.get("qa_fixture", ""),
        )
        if task.kind not in ("pipeline", "qa"):
            raise ValueError(f"{path}: kind must be 'pipeline' or 'qa', got {task.kind!r}")
        if not selected or task.id in selected:
            tasks.append(task)
    if selected:
        missing = set(selected) - {t.id for t in tasks}
        if missing:
            raise ValueError(f"unknown task id(s): {', '.join(sorted(missing))}")
    return tasks


def _make_writable_and_retry(func: Any, path: str, _exc: BaseException) -> None:
    # Git marks its object files read-only; on Windows rmtree cannot delete
    # them until the flag is cleared.
    os.chmod(path, stat.S_IWRITE)
    func(path)


def remove_tree(path: Path) -> None:
    """Delete a scratch tree, read-only git objects included (Windows)."""
    shutil.rmtree(path, onexc=_make_writable_and_retry)


def _run(cmd: list[str], cwd: Path, env: dict[str, str] | None = None, check: bool = True,
         stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        cmd, cwd=cwd, env=env, input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL,
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    if check and proc.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} failed ({proc.returncode}): {proc.stderr[-2000:]}")
    return proc


def task_env(tasks_dir: Path) -> dict[str, str]:
    """Environment for a task's own scripts: they import checklib from here."""
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(EVALS_DIR), env.get("PYTHONPATH", "")]))
    return env


def isolated_env(scratch: Path) -> dict[str, str]:
    """Environment for agent runs: no GitHub/Azure credentials, no git prompts.

    The clone has no remote either, so an agent that ignores the tracker
    abstraction cannot reach the real issues or push anything.
    """
    env = dict(os.environ)
    for key in ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "AZURE_DEVOPS_EXT_PAT"):
        env.pop(key, None)
    gh_dir = scratch / "gh-config"
    gh_dir.mkdir(exist_ok=True)
    env["GH_CONFIG_DIR"] = str(gh_dir)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["TRACKER_BACKEND"] = "file"
    return env


def set_config_line(text: str, key: str, value: str) -> str:
    """Replace a ``key: value`` line in CLAUDE.md, or append it."""
    pattern = re.compile(rf"^{re.escape(key)}:.*$", re.MULTILINE)
    if pattern.search(text):
        return pattern.sub(f"{key}: {value}", text)
    return text.rstrip("\n") + f"\n{key}: {value}\n"


def tracker_file_body(task: Task, with_fixture: bool = True) -> str:
    """Initial tracker file content for a task, optionally with the QA handoff."""
    body = (
        f"# Task: {task.title}\n\n## Raw Description\n{task.raw.strip()}\n\n"
        "## Priority\nmedium\n\n---\n"
        "<!-- Below this line is filled by agents — do not edit manually -->\n"
    )
    if with_fixture and task.qa_fixture:
        fixture = task.qa_fixture.replace("{impl_commit}", "none: the change is in the working tree")
        body += "\n" + fixture.strip() + "\n\n<!-- tracker:state=ready-for-qa -->\n"
    return body


def tracker_path(repo: Path) -> Path | None:
    """The task's tracker file, wherever its state put it."""
    found = sorted((repo / "tracker").rglob("001-*.md"))
    return found[0] if found else None


def prepare_clone(task: Task, source: Path, scratch: Path, cfg: Config) -> Path:
    """Clone the target repo at the task's base commit and install this team."""
    repo = scratch / "repo"
    _run(["git", "clone", "--quiet", "--no-hardlinks", str(source), str(repo)], cwd=scratch)
    _run(["git", "checkout", "--quiet", task.base], cwd=repo)
    _run(["git", "remote", "remove", "origin"], cwd=repo)
    shutil.rmtree(repo / ".claude", ignore_errors=True)
    # Leftover file-tracker tasks would compete with the eval task.
    shutil.rmtree(repo / "tracker", ignore_errors=True)
    _run(["bash", str(PLAYBOOK_ROOT / "scripts" / "init-project.sh"), str(repo)], cwd=repo)

    claude_md = repo / "CLAUDE.md"
    text = claude_md.read_text(encoding="utf-8") if claude_md.exists() else ""
    claude_md.write_text(set_config_line(text, "tracker", "file"), encoding="utf-8")
    exclude = repo / ".git" / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    with exclude.open("a", encoding="utf-8") as fh:
        fh.write("\n.venv\nlogs/\n")
    if cfg.venv is not None:
        (repo / ".venv").symlink_to(cfg.venv, target_is_directory=True)

    env = task_env(task.directory.parent)
    setup = task.directory / "setup.py"
    if setup.exists():
        _run([sys.executable, str(setup), str(repo)], cwd=repo, env=env)

    state = "todo" if task.kind == "pipeline" else "in-progress"
    tracker = repo / "tracker" / f"001-{task.slug}.{state}.md"
    tracker.parent.mkdir(exist_ok=True)
    tracker.write_text(tracker_file_body(task), encoding="utf-8")
    commit(repo, f"eval base: {task.id}")

    # QA tasks: the change under review stays uncommitted, as a SWE leaves it.
    change = task.directory / "change.py"
    if change.exists():
        _run([sys.executable, str(change), str(repo)], cwd=repo, env=env)
    return repo


def commit(repo: Path, message: str, *paths: str) -> None:
    _run(["git", "add", "-A", *(["--", *paths] if paths else [])], cwd=repo)
    _run(
        ["git", "-c", "user.name=eval", "-c", "user.email=eval@localhost", "commit", "--quiet",
         "--no-verify", "--allow-empty", "-m", message, *(["--", *paths] if paths else [])],
        cwd=repo,
    )


def read_log_line(log: Path, seen: int) -> dict[str, Any]:
    """The record run_headless.py appended after the ``seen`` first lines."""
    if not log.exists():
        return {}
    lines = [line for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]
    for line in reversed(lines[seen:]):
        try:
            return json.loads(line)
        except json.JSONDecodeError:
            continue
    return {}


def run_stage(agent: str, prompt: str, repo: Path, env: dict[str, str], cfg: Config,
              stdin: str | None = None) -> dict[str, Any]:
    """Run one role through run_headless.py, as /execute does, and return its metrics."""
    limits = STAGE_LIMITS[agent]
    launcher = cfg.launcher or repo / ".claude" / "scripts" / "run_headless.py"
    log = repo.parent / "headless.jsonl"
    seen = len(log.read_text(encoding="utf-8").splitlines()) if log.exists() else 0
    cmd = [
        sys.executable, str(launcher),
        "--agent", agent,
        "--label", LABEL,
        "--max-budget-usd", f"{limits['budget_usd'] * cfg.budget_scale:.2f}",
        "--max-turns", str(int(limits["max_turns"])),
        "--permission-mode", "default",
        "--timeout", str(cfg.stage_timeout_s),
        "--wait", "0",
        "--log", str(log),
        "--allowed-tools", *cfg.allowed_tools,
    ]
    if agent not in OWN_MODEL:
        cmd += ["--model", cfg.model]
    if stdin is not None:
        cmd.append("--with-stdin")
    cmd += ["--", prompt]
    started = time.monotonic()
    try:
        proc = subprocess.run(
            cmd, cwd=repo, env=env, input=stdin if stdin is not None else "",
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=cfg.stage_timeout_s + 120, check=False,
        )
        answer, stderr, returncode, timed_out = proc.stdout, proc.stderr, proc.returncode, False
    except subprocess.TimeoutExpired:
        answer, stderr, returncode, timed_out = "", "", -1, True
    record = read_log_line(log, seen)
    reasons = [str(r) for r in record.get("reasons", [])]
    warnings = [str(w) for w in record.get("warnings", [])]
    hit_limit = timed_out or any(re.search(r"max.turns|budget|timeout|timed out", r, re.IGNORECASE)
                                 for r in reasons)
    return {
        "agent": agent,
        "exit_code": returncode,
        "status": record.get("status", "crashed" if returncode not in (0, 2) else "usage"),
        "reasons": reasons,
        "warnings": warnings,
        "cost_usd": float(record.get("cost_usd") or 0.0),
        "turns": int(record.get("num_turns") or 0),
        "duration_s": round(time.monotonic() - started, 1),
        "timed_out": timed_out,
        "hit_limit": hit_limit,
        "models": sorted(record.get("models_used") or []),
        "result_tail": answer[-1500:],
        "stderr_tail": stderr[-800:],
        # Searched in the whole reply, not just the tail kept above.
        "markers": [m for m in STAGE_MARKERS if m in answer],
        "usage_limited": bool(USAGE_LIMIT_RE.search(answer + "\n" + "\n".join(reasons))),
    }


def is_question(stage: dict[str, Any]) -> bool:
    """Exit 3 only because the role asked a question (execute: ask the PM first)."""
    return stage["exit_code"] == 3 and bool(stage["reasons"]) and all(
        r.startswith(QUESTION_REASON) for r in stage["reasons"])


def stop_outcome(stage: dict[str, Any]) -> str | None:
    """How /execute would stop the task after this step, or None to read its markers."""
    code = stage["exit_code"]
    if code == 0:
        return None
    if code == 6:
        return "breaker-stopped"
    return f"{stage['agent']}-{EXIT_OUTCOME.get(code, 'crashed')}"


def tracker_call(repo: Path, env: dict[str, str], *args: str) -> None:
    """Run a tracker_* command in the clone, as the orchestrator would."""
    command = "source .claude/env.sh >/dev/null && " + " ".join(_quote(a) for a in args)
    _run(["bash", "-c", command], cwd=repo, env=env)


def _quote(arg: str) -> str:
    return "'" + arg.replace("'", "'\\''") + "'"


def team_script(repo: Path, env: dict[str, str], name: str, *args: str,
                stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return _run([sys.executable, str(repo / ".claude" / "scripts" / name), *args], cwd=repo, env=env,
                check=False, stdin=stdin)


def ask_pm(state: str, repo: Path, env: dict[str, str], cfg: Config,
           stages: list[dict[str, Any]]) -> bool:
    """/execute: a SWE or QA question goes to the PM first. True when it answered."""
    stages.append(run_stage("product-manager", f"Answer the blocked agent on issue #{ISSUE}", repo, env, cfg))
    if stages[-1]["exit_code"] != 0 or "ANSWERED:" not in stages[-1]["markers"]:
        return False
    tracker_call(repo, env, "tracker_unblock_issue", "--id", str(ISSUE))
    tracker_call(repo, env, "tracker_transition", "--id", str(ISSUE), "--to-state", state)
    return True


def run_role(agent: str, prompt: str, state: str, repo: Path, env: dict[str, str], cfg: Config,
             stages: list[dict[str, Any]], stdin: str | None = None) -> dict[str, Any]:
    """One launch, with the PM answering a question once, then the same role again."""
    stage = run_stage(agent, prompt, repo, env, cfg, stdin)
    stages.append(stage)
    if agent in ("software-engineer", "tester") and is_question(stage) and ask_pm(state, repo, env, cfg, stages):
        stage = run_stage(agent, prompt, repo, env, cfg, stdin)
        stages.append(stage)
    return stage


def qa_outcome(stage: dict[str, Any], repo: Path) -> str:
    """Return PASS, FAIL, BLOCKED or UNKNOWN for a tester step.

    Uses the agent's closing marker first, then the last verdict line in the
    tracker file, so a step that forgets the marker is still classified.
    """
    match = QA_MARKER_RE.search(stage.get("result_tail", ""))
    if match:
        word = match.group(1)
        return "FAIL" if word.startswith("CYCLE") else word
    verdicts: list[str] = []
    for path in sorted((repo / "tracker").rglob("*.md")):
        verdicts += VERDICT_RE.findall(path.read_text(encoding="utf-8", errors="replace"))
    return verdicts[-1].upper() if verdicts else "UNKNOWN"


def latest_qa_report(repo: Path) -> str:
    """Text of the last ``## QA Report`` section across tracker files."""
    text = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in sorted((repo / "tracker").rglob("*.md")))
    idx = text.rfind("## QA Report")
    return text[idx:] if idx >= 0 else ""


def run_check(task: Task, repo: Path) -> dict[str, Any]:
    """Run the task's deterministic check (``check.py <repo>``) if it has one."""
    check = task.directory / "check.py"
    if not check.exists():
        return {"success": None, "detail": "no check"}
    proc = _run([sys.executable, str(check), str(repo)], cwd=repo, env=task_env(task.directory.parent), check=False)
    try:
        out = json.loads(proc.stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError):
        out = {"success": False, "detail": f"check crashed: {proc.stderr[-800:]}"}
    return out


def bug_found(task: Task, verdict: str, report: str) -> bool | None:
    """For a seeded-bug QA task: FAIL verdict whose report names the bug."""
    if task.expect.get("qa_verdict") != "FAIL":
        return None
    if verdict != "FAIL":
        return False
    lowered = report.lower()
    groups: list[list[str]] = task.expect.get("bug_keywords", [])
    return all(any(word.lower() in lowered for word in group) for group in groups)


def valid_finding(task: Task, text: str) -> bool:
    """A flag on a "healthy" task that names a real flaw of the task itself.

    ``expect.valid_findings`` lists keyword groups; the flag counts when every
    group has a word in the text. Example: a test that cites a textbook value
    the textbook does not print. Raising it is right, not a false alarm.
    """
    groups: list[list[str]] = task.expect.get("valid_findings", [])
    lowered = text.lower()
    return bool(groups) and all(any(word.lower() in lowered for word in group) for group in groups)


def _has_marker(stage: dict[str, Any], marker: str) -> bool:
    return marker in stage.get("markers", []) or marker in stage.get("result_tail", "")


def groomed(stage: dict[str, Any], repo: Path) -> bool:
    """The PM groomed the task: either it said so, or the tracker shows it.

    A step judged from the tracker is flagged with ``marker_missing``.
    """
    if _has_marker(stage, "GROOMED"):
        return True
    found = any((repo / "tracker").glob("001-*.groomed.md"))
    stage["marker_missing"] = found
    return found


def pm_verdict(stage: dict[str, Any], repo: Path) -> str:
    """ACCEPTED, REJECTED or NONE for a PM acceptance step.

    The reply marker comes first. Without it, the last "PM Acceptance:"
    heading the PM wrote into the tracker decides. Such a step is flagged
    with ``marker_missing``.
    """
    for word in ("REJECTED", "ACCEPTED"):
        if _has_marker(stage, f"{word}:"):
            return word
    headings: list[str] = []
    for path in sorted((repo / "tracker").rglob("001-*.md")):
        headings += PM_TRACKER_RE.findall(path.read_text(encoding="utf-8", errors="replace"))
    if not headings:
        return "NONE"
    stage["marker_missing"] = True
    return "REJECTED" if headings[-1] == "REJECTED" else "ACCEPTED"


def acceptance_tests(repo: Path, env: dict[str, str], cfg: Config, stages: list[dict[str, Any]]) -> str | None:
    """/execute step 2c: QA writes the acceptance tests, the human approves them.

    The runner plays the human and approves them as written: a human who reads
    them would only make the team look better. Returns a stop outcome, or None.
    """
    name = f"tests/acceptance/issue_{ISSUE}.py"
    for _attempt in range(2):
        code = team_script(repo, env, "acceptance.py", "check", "--issue", str(ISSUE)).returncode
        if code == 0:
            return None
        if code == 4:
            commit(repo, f"[ISSUE-{ISSUE}] approve acceptance tests", name)
            continue
        if code != 3 or _attempt:
            return "acceptance-tests-missing"
        stage = run_role("tester", f"Job 0: write the acceptance tests of issue #{ISSUE}", "ready-for-dev",
                         repo, env, cfg, stages)
        if (stop := stop_outcome(stage)) is not None:
            return stop
    code = team_script(repo, env, "acceptance.py", "check", "--issue", str(ISSUE)).returncode
    return None if code == 0 else "acceptance-tests-missing"


def collect_worktree(repo: Path, env: dict[str, str]) -> None:
    """/execute: bring a SWE worktree's changes back into the checkout."""
    tracker = tracker_path(repo)
    found = WORKTREE_RE.findall(tracker.read_text(encoding="utf-8", errors="replace")) if tracker else []
    if found and Path(found[-1].strip()).resolve() != repo.resolve():
        team_script(repo, env, "worktree_handoff.py", "collect", "--issue", str(ISSUE), "--worktree", found[-1].strip())


def review(repo: Path, env: dict[str, str], cfg: Config, stages: list[dict[str, Any]]) -> str | None:
    """/execute step 2d, first half: the read-only reviewer, its answer posted for the tester."""
    team_script(repo, env, "worktree_handoff.py", "review", "--issue", str(ISSUE))
    tracker = tracker_path(repo)
    issue = tracker.read_text(encoding="utf-8", errors="replace") if tracker else ""
    stage = run_role(
        "qa-reviewer",
        f"Review issue #{ISSUE}. Diff: .claude/review/issue-{ISSUE}.diff. "
        "The issue follows, with its Groomed Specification and the Files Changed table:",
        "ready-for-qa", repo, env, cfg, stages, stdin=issue)
    if (stop := stop_outcome(stage)) is not None:
        return stop
    answer = stage["result_tail"].strip()
    if answer:
        tracker_call(repo, env, "tracker_comment_issue", "--id", str(ISSUE), "--body", answer)
    return None


def run_pipeline(task: Task, repo: Path, env: dict[str, str], cfg: Config) -> dict[str, Any]:
    """PM grooming → QA acceptance tests → SWE → reviewer + QA (up to 3 cycles) → PM acceptance."""
    stages: list[dict[str, Any]] = []
    verdicts: list[str] = []
    checks_after_swe: list[bool | None] = []
    current = {"stages": stages, "qa_verdicts": verdicts, "checks_after_swe": checks_after_swe}

    stage = run_role("product-manager", f"Groom issue #{ISSUE}", "needs-grooming", repo, env, cfg, stages)
    if (stop := stop_outcome(stage)) is not None:
        return {**current, "outcome": stop}
    if not groomed(stage, repo):
        return {**current, "outcome": "pm-blocked"}
    if (stop := acceptance_tests(repo, env, cfg, stages)) is not None:
        return {**current, "outcome": stop}

    prompt, state = f"Implement issue #{ISSUE}", "ready-for-dev"
    for _cycle in range(MAX_QA_CYCLES):
        stage = run_role("software-engineer", prompt, state, repo, env, cfg, stages)
        collect_worktree(repo, env)
        checks_after_swe.append(run_check(task, repo).get("success"))
        if (stop := stop_outcome(stage)) is not None:
            return {**current, "outcome": stop}
        if "BLOCKED" in stage["result_tail"]:
            return {**current, "outcome": "swe-blocked"}
        if (stop := review(repo, env, cfg, stages)) is not None:
            return {**current, "outcome": stop}
        stage = run_role("tester", f"Test issue #{ISSUE}", "ready-for-qa", repo, env, cfg, stages)
        if (stop := stop_outcome(stage)) is not None:
            return {**current, "outcome": stop}
        verdict = qa_outcome(stage, repo)
        verdicts.append(verdict)
        if verdict != "FAIL":
            break
        patch = team_script(repo, env, "worktree_handoff.py", "path", "--issue", str(ISSUE)).stdout.strip()
        prompt = (f"Fix rework on issue #{ISSUE}. Read the latest QA Report or PM Rejection comment for specific "
                  f"failures. Handoff patch: {patch or 'none'}")
        state = "rework-needed"
    if not verdicts or verdicts[-1] != "PASS":
        return {**current, "outcome": "qa-" + (verdicts[-1].lower() if verdicts else "none")}
    stage = run_role("product-manager", f"Acceptance review for issue #{ISSUE}", "ready-for-acceptance",
                     repo, env, cfg, stages)
    if (stop := stop_outcome(stage)) is not None:
        return {**current, "outcome": stop}
    verdict = pm_verdict(stage, repo)
    return {**current, "outcome": {"ACCEPTED": "accepted", "REJECTED": "rejected"}.get(verdict, "pm-no-verdict")}


def run_qa_only(task: Task, repo: Path, env: dict[str, str], cfg: Config) -> dict[str, Any]:
    """The team's QA (reviewer, then tester) on a prepared change (seeded bug or healthy)."""
    stages: list[dict[str, Any]] = []
    stop = review(repo, env, cfg, stages)
    if stop is None:
        stage = run_role("tester", f"Test issue #{ISSUE}", "ready-for-qa", repo, env, cfg, stages)
        stop = stop_outcome(stage)
        # A refused verdict is one the orchestrator would not act on.
        verdict = "REFUSED" if stop is not None else qa_outcome(stage, repo)
    else:
        verdict = "REFUSED"
    return {"stages": stages, "outcome": stop or "qa-" + verdict.lower(), "qa_verdicts": [verdict],
            "checks_after_swe": []}


def verify(repo: Path, env: dict[str, str]) -> bool | None:
    """/execute step 2g: the team's own deterministic check before the commit."""
    if not (repo / ".claude" / "scripts" / "verify.py").exists():
        return None
    team_script(repo, env, "acceptance.py", "finish", "--issue", str(ISSUE))
    proc = team_script(repo, env, "verify.py")
    return proc.returncode == 0


def score(task: Task, run: dict[str, Any], final_check: dict[str, Any], report: str) -> dict[str, Any]:
    """Derive success, bugs found/missed and false alarms for one repetition."""
    verdicts = run["qa_verdicts"]
    first = verdicts[0] if verdicts else "UNKNOWN"
    if task.kind == "qa":
        expected = task.expect.get("qa_verdict", "PASS")
        found = bug_found(task, first, report)
        # The reviewer's caption lists generic defects, so only the tester and the PM count.
        judges = ("tester", "product-manager")
        tails = [s.get("result_tail", "") for s in run.get("stages", []) if s.get("agent") in judges]
        text = "\n".join([report, *tails])
        justified = expected == "PASS" and first != "PASS" and valid_finding(task, text)
        return {
            "success": (first == expected and (found is not False)) or justified,
            "bug_found": found,
            "bug_missed": (found is False) if found is not None else None,
            "false_alarm": expected == "PASS" and first == "FAIL" and not justified,
            "justified_flag": justified,
        }
    # Pipeline: success = accepted AND the hidden check passes on the final tree.
    checks = run["checks_after_swe"]
    return {
        "success": run["outcome"] == "accepted" and bool(final_check.get("success")),
        "bug_found": sum(1 for ok, v in zip(checks, verdicts, strict=False) if ok is False and v == "FAIL"),
        "bug_missed": sum(1 for ok, v in zip(checks, verdicts, strict=False) if ok is False and v == "PASS"),
        "false_alarm": sum(1 for ok, v in zip(checks, verdicts, strict=False) if ok is True and v == "FAIL"),
    }


def run_one(task: Task, rep: int, source: Path, cfg: Config, keep: bool = False) -> dict[str, Any]:
    """Run one repetition of one task in a fresh clone and return its record."""
    scratch = Path(tempfile.mkdtemp(prefix=f"devteam-eval-{task.id}-"))
    started = time.monotonic()
    record: dict[str, Any] = {"task": task.id, "kind": task.kind, "rep": rep, "model": cfg.model, "effort": "default",
                              "launcher": "run_headless"}
    try:
        repo = prepare_clone(task, source, scratch, cfg)
        env = isolated_env(scratch)
        run = run_pipeline(task, repo, env, cfg) if task.kind == "pipeline" else run_qa_only(task, repo, env, cfg)
        final_check = run_check(task, repo) if task.kind == "pipeline" else {"success": None}
        report = latest_qa_report(repo)
        record.update(run)
        record.update(score(task, run, final_check, report))
        record["qa_report_tail"] = report[-4000:]
        record["final_check"] = final_check
        if task.kind == "pipeline" and run["outcome"] == "accepted":
            record["verify_ok"] = verify(repo, env)
        stages = run["stages"]
        record["cost_usd"] = round(sum(s["cost_usd"] for s in stages), 4)
        record["turns"] = sum(s["turns"] for s in stages)
        # Work quality apart from the pipeline verdict: did the hidden check pass?
        record["work_ok"] = final_check.get("success")
        # Steps the runner had to judge from the tracker because the marker was missing.
        record["marker_misses"] = sum(1 for s in stages if s.get("marker_missing"))
        record["handoff_refusals"] = sum(1 for s in stages if s["exit_code"] == 5)
        record["questions_to_pm"] = sum(1 for s in stages if is_question(s))
        # The plan ran out mid-run: the record says nothing about the team.
        record["usage_limited"] = any(s.get("usage_limited") for s in stages)
        record["hit_limit"] = any(s["hit_limit"] for s in stages)
    except Exception as exc:  # noqa: BLE001 — record the failure, keep the series going
        record.update({"error": f"{type(exc).__name__}: {exc}", "success": False, "cost_usd": 0.0})
    finally:
        record["duration_s"] = round(time.monotonic() - started, 1)
        if keep:
            record["scratch"] = str(scratch)
        else:
            remove_tree(scratch)
    return record


def usable(record: dict[str, Any]) -> bool:
    """A finished record that measures the team, not the machine or the plan."""
    if "error" in record or record.get("usage_limited"):
        return False
    return not any(USAGE_LIMIT_RE.search(s.get("result_tail", "")) for s in record.get("stages", []))


def completed_runs(out: Path) -> tuple[set[tuple[str, int]], float]:
    """(task, rep) pairs already usable in ``out``, and what they cost."""
    done: set[tuple[str, int]] = set()
    spent = 0.0
    if not out.exists():
        return done, spent
    for line in out.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        if usable(record):
            done.add((record["task"], int(record["rep"])))
            spent += float(record.get("cost_usd") or 0.0)
    return done, spent


def estimate(tasks: list[Task], reps: int) -> dict[str, float]:
    """Expected and worst-case spend for a series, from per-step figures."""
    expected = worst = 0.0
    for task in tasks:
        if task.kind == "qa":
            steps_expected = steps_worst = ["qa-reviewer", "tester"]
            steps_worst = [*steps_worst, "product-manager", "tester"]
        else:
            steps_expected = ["product-manager", "tester", "software-engineer", "qa-reviewer", "tester",
                              "product-manager"]
            steps_worst = (["product-manager", "tester", "product-manager", "tester"]
                           + ["software-engineer", "product-manager", "software-engineer", "qa-reviewer", "tester"]
                           * MAX_QA_CYCLES + ["product-manager"])
        expected += sum(STAGE_ESTIMATE_USD[s] for s in steps_expected)
        worst += sum(STAGE_LIMITS[s]["budget_usd"] for s in steps_worst)
    return {"expected_usd": round(expected * reps, 2), "worst_case_usd": round(worst * reps, 2)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", type=Path, help="local clone of the target repo")
    parser.add_argument("--tasks-dir", type=Path, required=True, help="folder of <id>/task.json")
    parser.add_argument("--tasks", nargs="*", help="task ids (default: all)")
    parser.add_argument("--reps", type=int, default=3)
    parser.add_argument("--model", default="opus", help="every role but the qa-reviewer, which keeps its own")
    parser.add_argument("--venv", type=Path, help="virtualenv with the project's test tools (default: SOURCE/.venv)")
    parser.add_argument("--budget-scale", type=float, default=1.0, help="multiply every per-step budget ceiling")
    parser.add_argument("--max-total-usd", type=float, default=None,
                        help="stop the series once this much has been spent (checked between runs)")
    parser.add_argument("--out", type=Path, default=EVALS_DIR / "results" / "run.jsonl")
    parser.add_argument("--launcher", type=Path, help="replacement for run_headless.py (tests)")
    parser.add_argument("--keep", action="store_true", help="keep scratch clones for inspection")
    parser.add_argument("--resume", action="store_true",
                        help="skip (task, rep) pairs already usable in --out; their cost counts toward the limit")
    parser.add_argument("--dry-run", action="store_true", help="print the plan and cost estimate only")
    args = parser.parse_args(argv)

    tasks = load_tasks(args.tasks_dir, args.tasks)
    plan = estimate(tasks, args.reps)
    print(f"{len(tasks)} task(s) x {args.reps} rep(s); expected ~${plan['expected_usd']}, "
          f"ceiling ${plan['worst_case_usd'] * args.budget_scale:.2f}")
    if args.dry_run:
        for task in tasks:
            print(f"  {task.id:28} {task.kind:8} base={task.base[:8]}  {task.title}")
        return 0
    if args.source is None:
        parser.error("--source is required")
    if args.launcher is None and shutil.which("claude") is None:
        parser.error("claude executable not found")
    source = args.source.resolve()
    venv = args.venv or (source / ".venv" if (source / ".venv").is_dir() else None)
    cfg = Config(model=args.model, budget_scale=args.budget_scale, launcher=args.launcher,
                 venv=venv.resolve() if venv else None)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    done, spent = completed_runs(args.out) if args.resume else (set(), 0.0)
    if done:
        print(f"Resuming: {len(done)} run(s) already done, ${spent:.2f} counted.")
    for rep in range(1, args.reps + 1):
        for task in tasks:
            if (task.id, rep) in done:
                continue
            if args.max_total_usd is not None and spent >= args.max_total_usd:
                print(f"Stopping: ${spent:.2f} spent, limit ${args.max_total_usd:.2f}.")
                return 3
            record = run_one(task, rep, source, cfg, keep=args.keep)
            with args.out.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record) + "\n")
            spent += float(record.get("cost_usd") or 0.0)
            print(f"[{task.id} rep {rep}] success={record.get('success')} cost=${record.get('cost_usd', 0):.2f} "
                  f"{record.get('duration_s')}s {record.get('outcome', record.get('error', ''))}", flush=True)
            if record.get("usage_limited"):
                print("Stopping: the claude.ai usage limit was reached. Re-run with --resume later.")
                return 4
    return 0


if __name__ == "__main__":
    sys.exit(main())
