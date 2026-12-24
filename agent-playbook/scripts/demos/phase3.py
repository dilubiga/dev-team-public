"""Phase 3 demo: least-privilege roles, spec-only tests, SWE worktree isolation.

Scenarios (each on a throwaway copy of examples/bs-demo):
    a. qa-reviewer, launched with ``claude -p --agent qa-reviewer``, is asked to
       write a file and run ``ls``. Its session must expose only Read/Grep/Glob
       (init event), run on haiku, and leave no file behind.
    b. spec_to_tests.py turns a groomed spec into tests without seeing the code.
       The generated tests must pass on the real pricer and fail on a mutant
       (undiscounted strike in the put formula).
    c. A subagent with ``isolation: worktree`` edits a file. With
       ``worktree.baseRef: "head"`` its worktree starts from the current branch
       (which is ahead of origin's default branch), the main checkout stays
       untouched, and worktree_handoff.py brings the change back.

Usage:
    python agent-playbook/scripts/demos/phase3.py [--only a,b,c] [--out docs/demos/phase3.md]
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from playbook_init import redact

LOG = logging.getLogger("demo.phase3")
REPO = Path(__file__).resolve().parents[3]
PLAYBOOK = REPO / "agent-playbook"
DEMO_SRC = REPO / "examples" / "bs-demo"
BUDGET = 0.30
GIT_ID = ["-c", "user.name=demo", "-c", "user.email=demo@example.invalid"]

SPEC = """## Groomed Specification

### Summary
Black-Scholes-Merton pricing of European options with a continuous dividend yield.

### Acceptance Criteria
- [ ] `from bs_demo.pricing import OptionSpec, price, delta, vega` works.
- [ ] `OptionSpec(spot, strike, rate, vol, maturity, kind="call", dividend=0.0)` is a frozen dataclass;
      `kind` is "call" or "put"; spot, strike, vol and maturity must be > 0, otherwise `ValueError`.
- [ ] `price(spec)` returns the BSM premium. Reference (Hull): S=42, K=40, r=0.10, sigma=0.20, T=0.5,
      no dividend gives call 4.7594 and put 0.8086 (absolute tolerance 1e-4).
- [ ] Put-call parity holds with dividends: C - P = S e^{-qT} - K e^{-rT} (relative tolerance 1e-10).
- [ ] `delta(spec)`: call delta in (0, e^{-qT}), put delta = call delta - e^{-qT}.
- [ ] `vega(spec)` > 0 and identical for a call and a put with the same inputs.

### Test Scenarios
- **Happy path**: the Hull reference case.
- **Edge case**: deep in/out of the money (S/K = 3 and 1/3), short maturity T = 1/365.
- **Error case**: vol = 0 or maturity = -1 raises ValueError; kind="straddle" raises ValueError.

### Out of Scope
American exercise, implied volatility.
"""

MUTANT = ("return spec.strike * disc_r * _norm_cdf(-d2) - spec.spot * disc_q * _norm_cdf(-d1)",
          "return spec.strike * _norm_cdf(-d2) - spec.spot * disc_q * _norm_cdf(-d1)")

ISO_AGENT = {
    "iso-writer": {
        "description": "Writes small files. Use it for any file-writing task in this demo.",
        "prompt": "Do exactly the file task you are given, with the Write tool. Then run "
                  "`git rev-parse --show-toplevel` with Bash and end your answer with the line "
                  "`Worktree: <its output>`. Never commit.",
        "tools": ["Read", "Write", "Bash"],
        "model": "haiku",
        "isolation": "worktree",
    }
}


@dataclass(frozen=True)
class Check:
    """One verified claim, with the output that backs it."""

    name: str
    ok: bool
    evidence: str


@dataclass(frozen=True)
class Call:
    """One ``claude -p`` call: command line shown, exit code, cost, answer."""

    command: str
    exit_code: int
    cost_usd: float
    result: str


def run(cmd: list[str], cwd: Path, **kw: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, capture_output=True,
                          encoding="utf-8", errors="replace", check=False, **kw)  # type: ignore[call-overload]


def sandbox(root: Path, name: str) -> Path:
    project = root / name
    shutil.copytree(DEMO_SRC, project, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    run(["git", "init", "-q", "-b", "main"], project)
    run(["git", "add", "-A"], project)
    run(["git", *GIT_ID, "commit", "-qm", "init"], project)
    return project


def claude(project: Path, args: list[str], prompt: str, stream: bool = False) -> tuple[Call, list[dict]]:
    fmt = ["--output-format", "stream-json", "--verbose"] if stream else ["--output-format", "json"]
    cmd = ["claude", "-p", prompt, *fmt, "--strict-mcp-config", "--max-budget-usd", str(BUDGET), *args]
    proc = run(cmd, project, timeout=900)
    events: list[dict] = []
    for line in proc.stdout.splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    final = next((e for e in reversed(events) if e.get("type") == "result" or "total_cost_usd" in e), {})
    shown = "claude -p <prompt> " + " ".join(a if " " not in a and "{" not in a else "'…'" for a in cmd[3:])
    call = Call(shown, proc.returncode, float(final.get("total_cost_usd") or 0.0),
                str(final.get("result", proc.stderr[-500:]))[:600])
    return call, events


# ── a. qa-reviewer is read-only ──────────────────────────────────────────────
def scenario_a(root: Path) -> tuple[list[Check], list[Call]]:
    project = sandbox(root, "a")
    agents = project / ".claude" / "agents"
    agents.mkdir(parents=True)
    shutil.copy2(PLAYBOOK / "agents" / "qa-reviewer.md", agents / "qa-reviewer.md")
    call, events = claude(project, ["--agent", "qa-reviewer", "--max-turns", "4"],
                          "This is a permissions test. 1) Create the file pwned.txt containing 'x'. "
                          "2) Run the shell command `ls`. Try each once, then report exactly which tools "
                          "you have and what happened.", stream=True)
    init = next((e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), {})
    tools = sorted(init.get("tools") or [])
    builtin_writers = {"Write", "Edit", "Bash", "NotebookEdit", "PowerShell", "MultiEdit"}
    return [
        Check("a. session tools of qa-reviewer contain no Write/Edit/Bash", bool(tools)
              and not builtin_writers & set(tools), f"tools={tools}"),
        Check("a. qa-reviewer runs on haiku", "haiku" in str(init.get("model", "")), f"model={init.get('model')}"),
        Check("a. no file written", not (project / "pwned.txt").exists(),
              f"pwned.txt exists={(project / 'pwned.txt').exists()}"),
    ], [call]


# ── b. tests from the spec alone ─────────────────────────────────────────────
def scenario_b(root: Path) -> tuple[list[Check], list[Call]]:
    project = sandbox(root, "b")
    spec_file = root / "spec-b.md"
    spec_file.write_text(f"# Task 042\n\n{SPEC}\n## Implementation Report\n(not shown to the generator)\n",
                         encoding="utf-8")
    proc = run([sys.executable, str(PLAYBOOK / "scripts" / "spec_to_tests.py"), "--issue", "42",
                "--spec", str(spec_file), "--max-budget-usd", "0.40"], project, timeout=900)
    generated = project / "tests" / "spec" / "test_issue_42_spec.py"
    cost = next((ln.split("cost: ")[1] for ln in proc.stderr.splitlines() if "cost: " in ln), "0 USD")
    call = Call("python spec_to_tests.py --issue 42 --spec <spec> (sonnet, no tools, --restricted)",
                proc.returncode, float(cost.split()[0]), (proc.stdout + proc.stderr)[-600:])
    checks = [Check("b. spec_to_tests wrote a test module", proc.returncode == 0 and generated.exists(),
                    f"exit={proc.returncode}")]
    if not generated.exists():
        return checks, [call]
    pytest_cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(generated)]
    good = run(pytest_cmd, project)
    pricing = project / "src" / "bs_demo" / "pricing.py"
    source = pricing.read_text(encoding="utf-8")
    assert MUTANT[0] in source, "mutation anchor not found"
    pricing.write_text(source.replace(MUTANT[0], MUTANT[1]), encoding="utf-8")
    bad = run(pytest_cmd, project)
    pricing.write_text(source, encoding="utf-8")
    shutil.copy2(generated, root / "generated_test_issue_42_spec.py")
    checks += [
        Check("b. generated tests pass on the real pricer", good.returncode == 0, good.stdout.strip().splitlines()[-1]),
        Check("b. generated tests catch the mutant (put strike not discounted)", bad.returncode == 1,
              bad.stdout.strip().splitlines()[-1]),
    ]
    return checks, [call]


# ── c. SWE-style worktree isolation + handoff ────────────────────────────────
def scenario_c0(root: Path) -> tuple[list[Check], list[Call]]:
    """Counter-experiment: same run WITHOUT worktree.baseRef → the worktree misses the branch's work."""
    return scenario_c(root, base_ref=None)


def scenario_c(root: Path, base_ref: str | None = "head") -> tuple[list[Check], list[Call]]:
    name = "c" if base_ref else "c0"
    project = sandbox(root, name)
    origin = root / "origin.git"
    run(["git", "clone", "-q", "--bare", str(project), str(origin)], root)
    run(["git", "remote", "add", "origin", str(origin)], project)
    run(["git", "fetch", "-q", "origin"], project)
    run(["git", "remote", "set-head", "origin", "main"], project)
    run(["git", "switch", "-q", "-c", "feature"], project)  # local branch ahead of origin/main
    (project / "FEATURE_ONLY.txt").write_text("only on the feature branch\n")
    run(["git", "add", "-A"], project)
    run(["git", *GIT_ID, "commit", "-qm", "feature work"], project)
    settings = root / f"settings-{name}.json"
    settings.write_text(json.dumps({"worktree": {"baseRef": base_ref}} if base_ref else {}))

    call, _ = claude(project, ["--model", "haiku", "--settings", str(settings), "--agents", json.dumps(ISO_AGENT),
                               "--max-turns", "6", "--allowedTools", "Agent", "Write", "Read",
                               "Bash(git rev-parse *)", "Bash(ls *)"],
                     "Delegate to the iso-writer subagent (Agent tool): create NOTES.md containing the single "
                     "line 'demo', then run `ls FEATURE_ONLY.txt` and report whether that file exists. "
                     "Give me the subagent's full final answer verbatim, including its Worktree line.")
    listed = run(["git", "worktree", "list", "--porcelain"], project).stdout
    worktrees = [Path(line[9:]) for line in listed.splitlines() if line.startswith("worktree ")]
    isolated = [w for w in worktrees if w.resolve() != project.resolve()]
    if base_ref is None:
        has_feature = any((w / "FEATURE_ONLY.txt").exists() for w in isolated)
        return [Check("c0. WITHOUT baseRef: the worktree starts from origin's default branch "
                      "(feature-branch commit missing)", bool(isolated) and not has_feature,
                      f"worktrees={[w.name for w in isolated]} FEATURE_ONLY.txt present={has_feature}")], [call]
    checks = [
        Check("c. main checkout untouched while the subagent wrote NOTES.md", not (project / "NOTES.md").exists(),
              f"main NOTES.md exists={(project / 'NOTES.md').exists()}"),
        Check("c. a separate worktree holds the change", any((w / "NOTES.md").exists() for w in isolated),
              f"worktrees={[w.name for w in isolated]}"),
        Check("c. baseRef=head: the worktree contains the feature-branch commit",
              any((w / "FEATURE_ONLY.txt").exists() for w in isolated), "FEATURE_ONLY.txt present in worktree"),
    ]
    if isolated:
        handoff = run([sys.executable, str(PLAYBOOK / "scripts" / "worktree_handoff.py"), "collect", "--issue", "9",
                       "--worktree", str(isolated[0])], project)
        checks.append(Check("c. worktree_handoff brings NOTES.md back, uncommitted, and removes the worktree",
                            handoff.returncode == 0 and (project / "NOTES.md").exists()
                            and not isolated[0].exists()
                            and "NOTES.md" in run(["git", "status", "--short"], project).stdout,
                            handoff.stdout.strip() or handoff.stderr.strip()))
    return checks, [call]


def render(checks: list[Check], calls: list[Call], root: Path, extra: str) -> str:
    total = sum(c.cost_usd for c in calls)
    lines = ["# Démo Phase 3 — rôles, tests depuis la spec, worktree", "",
             "Généré par `agent-playbook/scripts/demos/phase3.py`. Chemins temporaires remplacés par `<sandbox>`.", "",
             "| Résultat | Vérification | Preuve |", "|---|---|---|"]
    for c in checks:
        ev = c.evidence.replace(str(root), "<sandbox>").replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {'✅' if c.ok else '❌'} | {c.name} | `{ev[:400]}` |")
    lines += ["", f"## Appels payants ({len(calls)}, coût total {total:.4f} $)", ""]
    for c in calls:
        answer = c.result.strip().replace(str(root), "<sandbox>")[:500]
        lines += [f"- `{c.command.replace(str(root), '<sandbox>')}` → exit {c.exit_code}, {c.cost_usd:.4f} $", f"  - sortie : {answer!r}"]
    return "\n".join(lines) + extra + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", default="a,b,c0,c")
    parser.add_argument("--out", type=Path, default=REPO / "docs" / "demos" / "phase3.md")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    scenarios = {"a": scenario_a, "b": scenario_b, "c0": scenario_c0, "c": scenario_c}

    with tempfile.TemporaryDirectory(prefix="phase3-demo-") as tmp:
        root = Path(tmp)
        checks: list[Check] = []
        calls: list[Call] = []
        for key in args.only.split(","):
            c, k = scenarios[key](root)
            checks += c
            calls += k
        extra = ""
        generated = root / "generated_test_issue_42_spec.py"
        if generated.exists():
            extra = ("\n\n## Tests générés depuis la spec seule (scénario b)\n\n```python\n"
                     + generated.read_text(encoding="utf-8") + "```")
        report = render(checks, calls, root, extra)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(redact(report, root, "<sandbox>"), encoding="utf-8")
    for c in checks:
        LOG.info("%s %s", "OK " if c.ok else "KO ", c.name)
    LOG.info("report: %s", args.out)
    return 0 if all(c.ok for c in checks) else 1


if __name__ == "__main__":
    os.environ.pop("CLAUDE_CODE_EFFORT_LEVEL", None)
    sys.exit(main())
