"""Set up a throwaway project to try a whole ``/execute`` with real agents, then report on it.

    python3 agent-playbook/scripts/demos/execute_trial.py prepare      # free: no agent is started
    python3 agent-playbook/scripts/demos/execute_trial.py report       # free: reads what the trial left
    python3 agent-playbook/scripts/demos/execute_trial.py refresh      # free: takes the fixed team, keeps the ticket

``prepare`` creates ``~/essai-execute`` (or ``--folder``):

    venv/      pytest, ruff, black, isort, mypy: pinned and hash-checked (requirements-trial.txt)
    project/   bs-demo with the team and one ticket, committed

A human then runs ``claude`` in ``project/`` and types ``/execute``: only a human can
accept the trust prompt, approve the launches and say yes to the commit.

Cost. The roles share ROLES_BUDGET_USD, enforced by batch.py. A run reserves its own
ceiling first, and the default ceilings (10 $ for the software-engineer) would not fit,
so this project sets smaller ones in CLAUDE.md, and sonnet instead of opus. The session
that runs ``/execute`` is outside that budget: Claude Code only takes a dollar limit
with ``-p``. Watch it with ``/cost``.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import logging
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from playbook_init import PLAYBOOK, redact, run_init

LOG = logging.getLogger("execute_trial")
REPO = PLAYBOOK.parent
ROLES_BUDGET_USD = 3.75
SESSION_RESERVE_USD = 1.25  # what is left of 5 $ for the session that orchestrates
CAPS_USD = {"product-manager": 0.60, "software-engineer": 1.20, "tester": 0.90, "qa-reviewer": 0.20,
            "technical-writer": 0.50, "oncall-engineer": 0.50, "refactoring-reviewer": 0.50}
TEAM_FILES = ("agents", "hooks", "lib", "rules", "scripts", "skills", "env.sh", "settings.json", "write-scopes.json")
TITLE = "Add gamma to the pricer"
TICKET = """Add a public function `gamma(spec: OptionSpec) -> float` to `src/bs_demo/pricing.py`.

It returns d2V/dS2 of the Black-Scholes-Merton price, per unit of spot squared, with the
dividend yield: gamma = exp(-q*T) * N'(d1) / (S * vol * sqrt(T)). It is the same for a call and a put.
Invalid inputs are already refused by `OptionSpec`: nothing to add there.

Acceptance criteria:
- call and put gammas are equal for the same inputs (absolute tolerance 1e-14);
- gamma matches the central difference of `delta` with h = 1e-3 * S (relative tolerance 1e-4) for
  S = 100, K in {80, 100, 120}, r = 0.05, q = 0.02, vol = 0.2, T = 1;
- gamma is > 0 on those cases.

Out of scope: theta, rho, the golden file, any change to the existing functions.
"""


def run(cmd: Sequence[str | Path], cwd: Path) -> str:
    """Run a command and return its output.

    Raises:
        RuntimeError: If it fails, with the end of its output.
    """
    proc = subprocess.run([str(c) for c in cmd], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                          encoding="utf-8", errors="replace", check=False)
    if proc.returncode:
        raise RuntimeError(f"{' '.join(str(c) for c in cmd)[:120]}: exit {proc.returncode}\n"
                           f"{(proc.stdout + proc.stderr)[-1500:]}")
    return proc.stdout


def set_ceilings(guide: Path) -> None:
    """Write CAPS_USD in CLAUDE.md, after execute_budget_usd. Leaves a line that is already there."""
    text = guide.read_text(encoding="utf-8")
    if re.search(r"^role_budget_usd:", text, re.MULTILINE):
        return
    line = "role_budget_usd: " + ", ".join(f"{role}={usd}" for role, usd in CAPS_USD.items())
    text, count = re.subn(r"^execute_budget_usd: .*$", lambda m: f"{m[0]}\n{line}", text, flags=re.MULTILINE)
    if count != 1:
        raise ValueError("CLAUDE.md must have one execute_budget_usd line")
    guide.write_text(text, encoding="utf-8", newline="\n")


def tune(project: Path) -> None:
    """One ticket at a time, a small budget, sonnet instead of opus."""
    guide = project / "CLAUDE.md"
    text, count = re.subn(r"^batch_size: \d+$", f"batch_size: 1\nmax_parallel: 1\nexecute_budget_usd: {ROLES_BUDGET_USD}",
                          guide.read_text(encoding="utf-8"), flags=re.MULTILINE)
    if count != 1:
        raise ValueError("CLAUDE.md must have one batch_size line")
    guide.write_text(text, encoding="utf-8", newline="\n")
    set_ceilings(guide)
    for agent in (project / ".claude" / "agents").glob("*.md"):
        body = agent.read_text(encoding="utf-8")
        agent.write_text(re.sub(r"^model: opus$", "model: sonnet", body, count=1, flags=re.MULTILINE),
                         encoding="utf-8", newline="\n")


def missing_tools() -> list[str]:
    """What this machine lacks. The first word says whether the trial can go on without it."""
    found = []
    if not shutil.which("claude"):
        found.append("required: Claude Code (`claude` is not in the PATH)")
    else:
        plugins = subprocess.run(["claude", "plugin", "list", "--json"], stdin=subprocess.DEVNULL, capture_output=True,
                                 encoding="utf-8", errors="replace", check=False).stdout
        if '"superpowers@' not in plugins:
            found.append("required: superpowers. In Claude Code: /plugin install superpowers@claude-plugins-official")
    if sys.platform == "linux" and not (shutil.which("bwrap") and shutil.which("socat")):
        found.append("advised: the sandbox needs bubblewrap and socat (`sudo apt install bubblewrap socat`)")
    return found


def prepare(folder: Path) -> Path:
    """Create the venv and the project. Starts no agent."""
    if sys.platform == "win32":
        raise RuntimeError("Linux or macOS only for now")
    if folder.exists():
        raise RuntimeError(f"{folder} already exists: choose another --folder, nothing was changed")
    if not importlib.util.find_spec("ensurepip"):  # Debian and Ubuntu ship it apart
        version = f"{sys.version_info.major}.{sys.version_info.minor}"
        raise RuntimeError(f"venv is not installed. Run: sudo apt install python{version}-venv. Nothing was created")
    project, python = folder / "project", folder / "venv" / "bin" / "python"
    folder.mkdir(parents=True)
    LOG.info("1/3 test tools (pinned, hash-checked)")
    run([sys.executable, "-m", "venv", folder / "venv"], folder)
    run([python, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--require-hashes",
         "--only-binary", ":all:", "-r", Path(__file__).with_name("requirements-trial.txt")], folder)
    LOG.info("2/3 project and ticket")
    shutil.copytree(REPO / "examples" / "bs-demo", project,
                    ignore=shutil.ignore_patterns("__pycache__", ".*_cache"))
    run_init(project)
    tune(project)
    with (project / ".gitignore").open("a", encoding="utf-8", newline="\n") as handle:
        handle.write("__pycache__/\n.*_cache/\n")  # a clean tree: /execute then checks that the start is green
    run(["git", "init", "-q"], project)
    run(["git", "config", "user.name", "trial"], project)  # this repository only: the agents' commits need a name
    run(["git", "config", "user.email", "trial@example.invalid"], project)
    activate = f'. "{folder}/venv/bin/activate" && source .claude/env.sh'
    create = f'{activate} && tracker_create_issue --title "$1" --body "$2" --type feature --priority high --role pm'
    run(["bash", "-c", create + " --state needs-grooming", "trial", TITLE, TICKET], project)
    run(["git", "add", "-A"], project)
    run(["git", "commit", "-qm", "trial: project, team and one ticket"], project)
    LOG.info("3/3 checks before spending anything")
    LOG.info("    %s", run(["bash", "-c", f"{activate} && team_preflight"], project).strip())
    LOG.info("    %s", run(["bash", "-c", f"{activate} && tracker_list_issues"], project).strip())
    run(["bash", "-c", f"{activate} && dev_team verify.py"], project)
    LOG.info("    verify.py: OK")
    return project


def refresh(project: Path) -> None:
    """Replace the team's files with the current ones, tuned the same way, and commit them.

    The ticket, the code, the logs, the budget and project.env stay.
    """
    tracked = run(["git", "status", "--porcelain", "--untracked-files=no", "--", ".claude", "CLAUDE.md"], project)
    if tracked.strip():
        raise RuntimeError(f"changes not committed in .claude/ or CLAUDE.md, nothing was changed:\n{tracked}")
    with tempfile.TemporaryDirectory(prefix="execute-trial-") as tmp:
        new = Path(tmp) / "project"
        shutil.copytree(REPO / "examples" / "bs-demo", new, ignore=shutil.ignore_patterns("__pycache__", ".*_cache"))
        run_init(new)
        tune(new)
        for name in TEAM_FILES:
            source, target = new / ".claude" / name, project / ".claude" / name
            if source.is_dir():
                shutil.copytree(source, target, dirs_exist_ok=True)
            else:
                shutil.copy2(source, target)
    set_ceilings(project / "CLAUDE.md")  # a trial prepared before this setting existed
    paths = ["CLAUDE.md", *(f".claude/{name}" for name in TEAM_FILES)]
    if run(["git", "status", "--porcelain", "--", *paths], project).strip():
        run(["git", "add", "--", *paths], project)
        run(["git", "commit", "-qm", "trial: current version of the team", "--", *paths], project)
    LOG.info("Team up to date. %s", run(["git", "log", "-1", "--stat", "--format=%h %s"], project).strip())


def report(project: Path) -> str:
    """What the trial did, from its log files. Paths are hidden: the text may be shared."""
    log = project / "logs" / "headless.jsonl"
    runs = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.is_file() else []
    lines = ["| Role | Status | Turns | Cost ($) | Minutes |", "|---|---|---|---|---|"]
    lines += [f"| {r['agent']} | {r['status']} | {r['num_turns']} | {r['cost_usd']:.3f} | {r['duration_s'] / 60:.1f} |"
              for r in runs]
    spent = sum(r["cost_usd"] for r in runs)
    lines += ["", f"Roles: {len(runs)} run(s), {spent:.2f} $. The budget below adds the writer of the tests.", ""]
    for r in runs:
        lines += [f"- {r['agent']}: {x}" for x in (*r["reasons"], *(f"to check: {w}" for w in r["warnings"]))]
    env = f'. "{project.parent}/venv/bin/activate" && source .claude/env.sh'
    for title, cmd in (("Budget", f"{env} && dev_team batch.py status"), ("Ticket", f"{env} && ls tracker"), ("Commits", "git log --oneline"),
                       ("Not committed", "git status --short"), ("Verdict", f"{env} && dev_team verify.py")):
        out = subprocess.run(["bash", "-c", cmd], cwd=project, stdin=subprocess.DEVNULL, capture_output=True,
                             encoding="utf-8", errors="replace", check=False)
        lines += ["", f"### {title}", "```", (out.stdout + out.stderr).strip(), "```"]
    return redact("\n".join(lines), project, "<project>")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("prepare", "report", "refresh"))
    parser.add_argument("--folder", type=Path, default=Path.home() / "essai-execute")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    folder = args.folder.expanduser().resolve()
    try:
        if args.command == "report":
            print(report(folder / "project"))
            return 0
        if args.command == "refresh":
            refresh(folder / "project")
            return 0
        project = prepare(folder)
    except (RuntimeError, OSError, ValueError, subprocess.CalledProcessError) as exc:
        LOG.error("KO: %s", exc)
        return 1
    missing = missing_tools()
    for item in missing:
        LOG.warning("    %s", item)
    if any(m.startswith("required") for m in missing):
        LOG.error("The project is ready, but install the required items above before the trial.")
    LOG.info('\nReady. Then:\n  cd "%s" && . ../venv/bin/activate && claude --model sonnet\n'
             "and type: /execute", project)
    return 0


if __name__ == "__main__":
    sys.exit(main())
