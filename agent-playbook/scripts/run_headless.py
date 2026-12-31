"""Run ``claude -p`` unattended, with limits, a log line and an honest exit code.

    python .claude/scripts/run_headless.py --agent tester "Test issue #7"
    python .claude/scripts/run_headless.py --model sonnet --permission-mode default \\
        --max-turns 15 --max-budget-usd 0.50 "Summarise the last CI failure"

``--agent`` takes a name (``tester``, or ``dev-team:tester`` from a plugin), never
a path: Claude Code answers "not found" to a path. A role of the team has its
own limits (ROLE_LIMITS) and its model comes from its agent file; an option on
the command line wins. Any other run must state its limits.

Always passed to Claude: ``--max-turns``, ``--max-budget-usd``, an explicit
``--permission-mode`` (never bypassPermissions), ``--output-format json`` and
``--strict-mcp-config`` (otherwise a project's ``.mcp.json`` servers start
without asking). CLAUDE_EXPECTED_MODEL is set for model_sentinel.py.

A role of the team must also back its result with evidence: tests that really
ran, on the final code, and files inside its write scope (handoff_gate.py).
With a ``--label``, a task that keeps failing is stopped (breaker.py).
A refused shell command does not stop a role that finished anyway with that
evidence: it becomes a line "to check". A refused edit, or a refused command
that pushes, deletes, installs or lifts a protection, still does.

A project can set its own dollar ceilings in CLAUDE.md, on one line:
    role_budget_usd: software-engineer=3, tester=1.5

Roles started at the same time wait for each other: one agent per checkout,
``max_parallel`` in all, within the budget of the /execute (batch.py).
``--task-worktree`` runs the role in the worktree of its task
(task_worktrees.py); the log, the breaker and the budget stay here.

One line per run goes to ``logs/headless.jsonl``: status, reasons, cost, turns,
models. The prompt is logged as a hash only.

Exit codes:
    0  finished
    1  error: is_error, limit reached, timeout, crash, unreadable output
    2  usage error (argparse)
    3  blocked: a tool call was refused, or the answer says "... BLOCKED"
    4  the answer came from another model than the one asked for
    5  handoff refused: the result is not backed by evidence, or files out of scope changed
    6  task stopped by its breaker: nothing was run, a human must reset it
    7  held: no budget left, or no free place in time. Nothing was run
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import shlex
import subprocess
import sys
import time
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

LOG = logging.getLogger("run_headless")
PERMISSION_MODES = ("default", "acceptEdits", "plan", "dontAsk", "auto")
UNTRUSTED = "has not been trusted"  # Claude Code's own warning, on stderr
BLOCKED = re.compile(r"^\W*(?:[A-Z]+ )+BLOCKED\b", re.MULTILINE)
FINISHED = re.compile(r"^\W*(?:SWE COMPLETE|QA PASS|QA (?:CYCLE \d+ )?FAIL|ACCEPTANCE TESTS READY|GROOMED|ANSWERED|ACCEPTED|REJECTED|DOCS DONE)\b",
                      re.MULTILINE)
SENSITIVE = re.compile(r"\bpush\b|\brm\b|\breset\b|\bclean\b|\bcurl\b|\bwget\b|\binstall\b|\bsudo\b|--write-manifest|--no-verify|"
                       r"\bgh\b|\baz\b|run_headless|breaker|batch\.py|task_worktrees|\.claude/|\.env\b|\.ssh|golden/|\bcommit\b|tracker_(?!view|list)")
EXIT_CODES = {"ok": 0, "error": 1, "blocked": 3, "wrong_model": 4, "unproven": 5, "stopped": 6, "held": 7}


AGENT_NAME = re.compile(r"[A-Za-z0-9_-]+(?::[A-Za-z0-9_-]+)?")
PLUGIN_PREFIX = "dev-team:"
TEAM = Path(__file__).resolve().parents[1]  # .claude/, or the plugin
IS_PLUGIN = (TEAM / ".claude-plugin" / "plugin.json").is_file()


@dataclass(frozen=True)
class RoleLimits:
    """Ceilings for one run of a role. Reaching one is an error, not a result."""

    max_turns: int
    max_budget_usd: float
    permission_mode: str = "default"


# A role that needs more than this is usually stuck: a bounded failure costs less than a runaway one.
ROLE_LIMITS = {
    "product-manager": RoleLimits(40, 5.0),
    "software-engineer": RoleLimits(80, 10.0),
    "tester": RoleLimits(60, 5.0),
    "qa-reviewer": RoleLimits(20, 1.0),
    "technical-writer": RoleLimits(40, 3.0),
    "oncall-engineer": RoleLimits(60, 5.0),
    "refactoring-reviewer": RoleLimits(40, 5.0),
}


def role_budgets(root: Path) -> dict[str, float]:
    """The ``role_budget_usd:`` line of CLAUDE.md: the project's own ceilings.

    Raises:
        ValueError: If it cannot be read whole: a typo must not bring a higher ceiling back.
    """
    file = root / "CLAUDE.md"
    found = re.search(r"^role_budget_usd:[ \t]*([^#\n]*)", file.read_text(encoding="utf-8") if file.is_file() else "", re.MULTILINE)
    budgets = {}
    for item in filter(None, (x.strip() for x in found.group(1).split(","))) if found else ():
        role, _, usd = (x.strip() for x in item.partition("="))
        if role not in ROLE_LIMITS or not re.fullmatch(r"\d+(\.\d+)?", usd) or float(usd) <= 0:
            raise ValueError(f"role_budget_usd in CLAUDE.md: cannot read `{item}`; write software-engineer=3, tester=1.5")
        budgets[role] = float(usd)
    return budgets


def role_of(agent: str) -> str:
    """The team role behind an agent name, with or without the plugin prefix."""
    return agent.removeprefix(PLUGIN_PREFIX)


def from_plugin(agent: str, root: Path) -> bool:
    """Whether this script's plugin provides the agent. A project's own ``.claude/agents/`` file wins."""
    return (IS_PLUGIN and role_of(agent) in ROLE_LIMITS
            and not (root / ".claude" / "agents" / f"{role_of(agent)}.md").is_file())


def agent_model(agent: str, root: Path) -> str:
    """The ``model:`` of the agent file, or "" (no file, or "inherit")."""
    file = (TEAM if from_plugin(agent, root) else root / ".claude") / "agents" / f"{role_of(agent)}.md"
    if not file.is_file():
        return ""
    parts = file.read_text(encoding="utf-8").split("---", 2)
    match = re.search(r"^model:[ \t]*(\S+)", parts[1], re.MULTILINE) if len(parts) == 3 else None
    return match.group(1) if match and match.group(1) != "inherit" else ""


@dataclass(frozen=True)
class RunConfig:
    """Limits and options of one run. Limits have no default here on purpose."""

    model: str
    max_turns: int
    max_budget_usd: float
    permission_mode: str
    agent: str = ""
    label: str = ""
    timeout_s: int = 1800
    allow_denials: bool = False
    extra: tuple[str, ...] = ()
    plugin_dirs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.max_turns < 1 or self.max_budget_usd <= 0 or self.timeout_s < 1:
            raise ValueError("max_turns, max_budget_usd and timeout_s must be positive")
        if self.permission_mode not in PERMISSION_MODES:
            raise ValueError(f"permission_mode must be one of {', '.join(PERMISSION_MODES)}")
        if self.agent and not AGENT_NAME.fullmatch(self.agent):
            raise ValueError(f"agent must be a name such as tester or dev-team:tester, not a path: {self.agent}")

    def command(self) -> list[str]:
        """The claude command line; the prompt goes through stdin."""
        cmd = ["claude", "-p", "--model", self.model, "--max-turns", str(self.max_turns),
               "--max-budget-usd", str(self.max_budget_usd), "--permission-mode", self.permission_mode,
               "--output-format", "json", "--strict-mcp-config"]
        for folder in self.plugin_dirs:
            cmd += ["--plugin-dir", folder]
        return [*cmd, *(("--agent", self.agent) if self.agent else ()), *self.extra]


@dataclass(frozen=True)
class RunRecord:
    """What is logged for one run."""

    ts: str
    label: str
    agent: str
    model: str
    models_used: tuple[str, ...]
    status: str
    exit_code: int
    reasons: tuple[str, ...]
    cost_usd: float
    num_turns: int
    duration_s: float
    session_id: str
    prompt_sha256: str
    warnings: tuple[str, ...] = ()
    cost_known: bool = True


def parse_output(stdout: str) -> dict[str, Any] | None:
    """The result object. Claude Code may print warning lines before it."""
    for line in reversed(stdout.strip().splitlines()):
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(data, list):
            data = next((e for e in reversed(data) if isinstance(e, dict) and e.get("type") == "result"), None)
        if isinstance(data, dict) and data.get("type") == "result":
            return data
    return None


def same_model(expected: str, actual: str) -> bool:
    """Same rule as model_sentinel.matches (hooks and scripts deploy to separate folders)."""
    want, got = (re.sub(r"\[.*\]$", "", m.strip().lower()) for m in (expected, actual))
    if want.startswith("claude-"):
        return bool(re.fullmatch(re.escape(want) + r"(-\d{8})?", got))
    return want in got.split("-")


def classify(data: dict[str, Any] | None, returncode: int, stderr: str, cfg: RunConfig) -> tuple[str, list[str]]:
    """(status, reasons). An error wins over a block, a block over a wrong model."""
    if data is None:
        return "error", [f"no JSON result (exit {returncode}): {stderr.strip()[-300:]}"]
    reasons = []
    if data.get("is_error") or data.get("subtype", "success") != "success" or returncode != 0:
        reasons.append(f"{data.get('subtype') or 'error'} (exit {returncode}): "
                       f"{str(data.get('result') or data.get('errors') or '')[:300]}")
        return "error", reasons
    if not cfg.allow_denials:
        for denial in data.get("permission_denials") or []:
            tool_input = denial.get("tool_input") or {}
            what = tool_input.get("command") or tool_input.get("file_path") or ""
            reasons.append(f"refused: {denial.get('tool_name')} {str(what)[:120]}".strip())
    marker = BLOCKED.search(str(data.get("result") or ""))
    if marker:
        reasons.append(f"the answer says: {marker.group(0).strip()}")
    if reasons:
        return "blocked", reasons
    used = list(data.get("modelUsage") or {})
    if used and not any(same_model(cfg.model, m) for m in used):
        return "wrong_model", [f"asked for {cfg.model}, answered by {', '.join(used)}"]
    return "ok", []


def finished(data: dict[str, Any] | None, reasons: Sequence[str]) -> bool:
    """Whether the role gave its result, and the only trouble is tool calls that were refused."""
    return (bool(reasons) and all(r.startswith("refused:") for r in reasons)
            and bool(FINISHED.search(str((data or {}).get("result") or ""))))


def harmless_refusals(data: dict[str, Any] | None, reasons: Sequence[str], gate: Any) -> bool:
    """Whether the role finished, and the only trouble is shell commands of no consequence that were refused."""
    denials = (data or {}).get("permission_denials") or []
    return (bool(denials) and finished(data, reasons)
            and all(d.get("tool_name") == "Bash" and (command := (d.get("tool_input") or {}).get("command"))
                    and (not SENSITIVE.search(command) or gate.no_consequence(command)) for d in denials))


def open_gate(cfg: RunConfig, cwd: Path) -> Any:
    """The evidence check of a team role, or None for any other run."""
    if role_of(cfg.agent) not in ROLE_LIMITS:
        return None
    from handoff_gate import Gate  # needs the project's hooks: imported only when a role runs

    return Gate.start(role_of(cfg.agent), cwd, cfg.label)


def open_breaker(cfg: RunConfig, cwd: Path) -> Any:
    """The history of the task a team role works on, or None."""
    if not cfg.label or role_of(cfg.agent) not in ROLE_LIMITS:
        return None
    from breaker import Breaker

    return Breaker(cwd, cfg.label)


def run(prompt: str, cfg: RunConfig, cwd: Path, log: Path | None = None, home: Path | None = None,
        wait_s: float = 7200) -> tuple[RunRecord, str]:
    """Run once. Returns the record (also appended to ``log``) and Claude's answer.

    A team role waits for its turn first. ``home`` is the main checkout, when ``cwd`` is a task's worktree.
    """
    home = home or cwd
    if role_of(cfg.agent) not in ROLE_LIMITS:
        return launch(prompt, cfg, cwd, log, home)
    from batch import Budget, Held, turn

    started = time.monotonic()
    try:
        with turn(home, cwd, wait_s):
            budget = Budget(home)
            run_id = budget.reserve(cfg.max_budget_usd, cfg.label, role_of(cfg.agent))
            record, answer = launch(prompt, cfg, cwd, log, home)
            if run_id and record.cost_known:
                budget.settle(run_id, record.cost_usd)
            return record, answer
    except Held as exc:
        return finish(prompt, cfg, started, {}, "held", [f"nothing was run: {exc}"], [], log)


def launch(prompt: str, cfg: RunConfig, cwd: Path, log: Path | None, home: Path) -> tuple[RunRecord, str]:
    """Check the breaker, start claude, judge the result."""
    started = time.monotonic()
    env = {**os.environ, "CLAUDE_EXPECTED_MODEL": cfg.model}
    for name in ("DEV_TEAM_ROOT", "DEV_TEAM_PROJECT"):  # set again by load_env.py, for the folder the agent works in
        env.pop(name, None)
    data: dict[str, Any] | None = None
    warnings: list[str] = []
    stderr = ""
    breaker = open_breaker(cfg, home)
    stopped = breaker.why_open() if breaker else ""
    if stopped:
        script = Path(__file__).with_name("breaker.py")
        script = script.relative_to(home) if script.is_relative_to(home) else script
        reset = f"python {shlex.quote(script.as_posix())} reset --label {shlex.quote(cfg.label)}"
        reason = f"nothing was run, {cfg.label} is stopped: {stopped}. A human finds out why, then runs: {reset}"
        return finish(prompt, cfg, started, {}, "stopped", [reason], [], log)
    try:
        gate = open_gate(cfg, cwd)
    except Exception as exc:  # noqa: BLE001 - whatever the cause, no check means no handoff
        return finish(prompt, cfg, started, {}, "unproven",
                      [f"nothing was run, the evidence check cannot start: {type(exc).__name__}: {exc}"], [], log)
    if gate:
        env["DEV_TEAM_EVIDENCE"] = str(gate.journal)
    try:
        proc = subprocess.run(cfg.command(), cwd=cwd, env=env, input=prompt, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=cfg.timeout_s, check=False)
        data, stderr = parse_output(proc.stdout), proc.stderr or ""
        status, reasons = classify(data, proc.returncode, proc.stderr or proc.stdout, cfg)
    except subprocess.TimeoutExpired:
        status, reasons = "error", [f"timeout after {cfg.timeout_s}s; cost unknown"]
    except OSError as exc:
        return finish(prompt, cfg, started, {}, "error", [f"cannot start claude: {exc}"], [], log)
    if gate and status in ("ok", "blocked"):  # a refused tool call does not hide what the agent did besides
        try:
            asked = any(r.startswith("the answer says") for r in reasons)
            verdict = gate.check(str((data or {}).get("result") or ""), finished=not asked)
            refusal, warnings = verdict.reasons, verdict.warnings
        except Exception as exc:  # noqa: BLE001 - a check that crashes proves nothing
            refusal = [f"the evidence check failed: {type(exc).__name__}: {exc}"]
        if refusal:
            status, reasons = "unproven", [*refusal, *reasons]
        elif status == "blocked" and UNTRUSTED not in stderr and harmless_refusals(data, reasons, gate):
            used = list((data or {}).get("modelUsage") or {})
            warnings = [*warnings, *reasons]
            status, reasons = "ok", []
            if used and not any(same_model(cfg.model, m) for m in used):
                status, reasons = "wrong_model", [f"asked for {cfg.model}, answered by {', '.join(used)}"]
    untrusted = False
    if UNTRUSTED in stderr:
        note = ("this folder is not trusted, so Claude Code ignored the project's allow rules: a human runs `claude` here "
                "once and accepts the trust prompt")
        if not any(r.startswith("refused:") for r in reasons):
            warnings = [*warnings, note]
        else:
            untrusted, reasons = True, [note, *reasons]
    if breaker and not untrusted:  # not the task's fault
        breaker.record_run(role_of(cfg.agent), status, reasons, str((data or {}).get("result") or ""),
                           finished=status == "blocked" and finished(data, reasons))
        stopped = breaker.why_open()
        if stopped:
            warnings = [*warnings, f"{cfg.label} is now stopped: {stopped}"]
    return finish(prompt, cfg, started, data or {}, status, reasons, warnings, log,
                  cost_known="total_cost_usd" in (data or {}))


def finish(prompt: str, cfg: RunConfig, started: float, data: dict[str, Any], status: str, reasons: Sequence[str],
           warnings: Sequence[str], log: Path | None, cost_known: bool = True) -> tuple[RunRecord, str]:
    """Build the record, log it, and return it with the answer."""
    record = RunRecord(
        ts=datetime.now(timezone.utc).isoformat(timespec="seconds"), label=cfg.label, agent=cfg.agent,  # noqa: UP017 (Python 3.10)
        model=cfg.model, models_used=tuple(data.get("modelUsage") or ()), status=status,
        exit_code=EXIT_CODES[status], reasons=tuple(reasons), cost_usd=float(data.get("total_cost_usd") or 0.0),
        num_turns=int(data.get("num_turns") or 0), duration_s=round(time.monotonic() - started, 1),
        session_id=str(data.get("session_id") or ""), prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest()[:16], warnings=tuple(warnings),
        cost_known=cost_known)
    if log is not None:
        append(log, record)
    return record, str(data.get("result") or "")


def append(log: Path, record: RunRecord) -> None:
    """One JSON line. A new log folder ignores itself in git."""
    if not log.parent.exists():
        log.parent.mkdir(parents=True)
        (log.parent / ".gitignore").write_text("*\n", encoding="utf-8")
    with log.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(asdict(record), ensure_ascii=False) + "\n")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("prompt", nargs="?", help="omit to read it from stdin")
    parser.add_argument("--model", help="alias or full model ID (exact version); default: the agent file's model")
    parser.add_argument("--max-turns", type=int, help="default: the role's limit")
    parser.add_argument("--max-budget-usd", type=float, help="default: the role's limit")
    parser.add_argument("--permission-mode", choices=PERMISSION_MODES, help="default: the role's mode")
    parser.add_argument("--agent", default="", help="agent name, not a path")
    parser.add_argument("--with-stdin", action="store_true", help="add what is piped in to the end of the prompt")
    parser.add_argument("--label", default="", help="free text for the log")
    parser.add_argument("--timeout", type=int, default=1800, help="seconds")
    parser.add_argument("--allow-denials", action="store_true", help="a refused tool call is not a failure")
    parser.add_argument("--settings", default="", help="passed to claude")
    parser.add_argument("--allowed-tools", nargs="*", default=[], help="passed to claude")
    parser.add_argument("--task-worktree", action="store_true", help="run in the worktree of the task named by --label issue-N")
    parser.add_argument("--wait", type=float, default=7200, help="seconds to wait for a free checkout and a free place")
    parser.add_argument("--log", type=Path, default=Path("logs") / "headless.jsonl")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="run_headless: %(message)s")
    extra = (["--settings", args.settings] if args.settings else []) + (
        ["--allowedTools", *args.allowed_tools] if args.allowed_tools else [])
    if args.agent and not AGENT_NAME.fullmatch(args.agent):
        parser.error(f"--agent takes a name such as tester or dev-team:tester, not a path: {args.agent}")
    args.label = re.sub(r"^issue-0+(?=\d)", "issue-", args.label)  # the file tracker writes #001: one name per task
    workdir = Path.cwd()
    if args.task_worktree:
        if not re.fullmatch(r"issue-\d+", args.label):
            parser.error("--task-worktree needs --label issue-N")
        workdir = workdir / ".claude" / "worktrees" / args.label
        if not (workdir / ".git").is_file():
            parser.error(f"{args.label} has no worktree: run `task_worktrees.py open` first")
    limits = ROLE_LIMITS.get(role_of(args.agent))
    if limits:
        args.max_turns = limits.max_turns if args.max_turns is None else args.max_turns
        try:
            own = role_budgets(Path.cwd()).get(role_of(args.agent), limits.max_budget_usd)
        except ValueError as exc:
            parser.error(str(exc))
        args.max_budget_usd = own if args.max_budget_usd is None else args.max_budget_usd
        args.permission_mode = args.permission_mode or limits.permission_mode
    args.model = args.model or (agent_model(args.agent, Path.cwd()) if args.agent else "")
    missing = [flag for flag, value in (("--model", args.model), ("--max-turns", args.max_turns),
                                        ("--max-budget-usd", args.max_budget_usd),
                                        ("--permission-mode", args.permission_mode)) if value in (None, "")]
    if missing:
        parser.error(f"missing {', '.join(missing)}: only a role of the team has defaults")
    try:
        plugin_dirs: tuple[str, ...] = ()
        if from_plugin(args.agent, Path.cwd()):
            # This very version, installed or not. DEV_TEAM_PLUGIN_DIRS: its dependencies, when they are not installed.
            others = os.environ.get("DEV_TEAM_PLUGIN_DIRS", "").split(os.pathsep)
            args.agent, plugin_dirs = PLUGIN_PREFIX + role_of(args.agent), (str(TEAM), *filter(None, others))
        cfg = RunConfig(args.model, args.max_turns, args.max_budget_usd, args.permission_mode, args.agent, args.label,
                        args.timeout, args.allow_denials, tuple(extra), plugin_dirs)
    except ValueError as exc:
        parser.error(str(exc))
    prompt = args.prompt if args.prompt is not None else sys.stdin.read()
    if args.with_stdin and args.prompt is not None:
        prompt += "\n\n" + sys.stdin.read()
    if not prompt.strip():
        parser.error("empty prompt")
    record, answer = run(prompt, cfg, workdir, args.log, Path.cwd(), args.wait)
    sys.stdout.write(answer + "\n")
    LOG.info("%s, %d turn(s), %.4f $%s", record.status, record.num_turns, record.cost_usd,
             "".join(f"\n  - {r}" for r in (*record.reasons, *(f"to check: {w}" for w in record.warnings))))
    return record.exit_code


if __name__ == "__main__":
    sys.exit(main())
