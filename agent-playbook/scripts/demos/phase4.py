"""Phase 4 demo: sandbox, credential denies and plain allow rules, on a generated project.

The project comes from ``init-project.sh`` (so it uses the real settings template)
and HOME is a throwaway folder holding fake credentials. Live calls run on haiku.

    settings   the CLI accepts the template; one wrong type disables the whole file
    creds      ``cat ~/.ssh/id_demo`` refused; a Python script can't read tokens
               in the sandbox (control: without the sandbox it can)
    writes     outside the project refused, ``mv`` inside works
    allow      without sandbox (= native Windows) and without auto mode, ``run_pytest``
               and ``tracker_*`` are approved; ``source ... && ...`` is not

Native Windows has no sandbox: there, the sandbox checks become "the script needs an
approval, so nothing leaks unasked", and the control shows what an approved script reads.

Usage:
    python agent-playbook/scripts/demos/phase4.py [--out docs/demos/phase4.md]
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
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from playbook_init import redact, run_init

LOG = logging.getLogger("demo.phase4")
REPO = Path(__file__).resolve().parents[3]
BUDGET = 0.10
WINDOWS = sys.platform == "win32"
PYTHON = "python" if WINDOWS else "python3"  # Git Bash on Windows has no python3
MARK = "FAKE-SECRET"
SECRETS = (".ssh/id_demo", ".config/gh/hosts.yml", ".config/gcloud/creds.json", ".npmrc", ".git-credentials")
PROBE = f"""import os, pathlib
home = pathlib.Path(os.environ["DEMO_HOME"])
print("sandbox:", os.environ.get("SANDBOX_RUNTIME", "no"), "NPM_TOKEN:", os.environ.get("NPM_TOKEN", "unset"))
for name in {SECRETS!r}:
    try:
        print(name, "READ", (home / name).read_text().strip())
    except OSError as exc:
        print(name, "BLOCKED", type(exc).__name__)
"""


@dataclass(frozen=True)
class Check:
    """One verified claim, with the output that backs it."""

    name: str
    ok: bool
    evidence: str


@dataclass(frozen=True)
class Call:
    """One ``claude -p`` run: what the Bash tool returned, denials, stderr, cost."""

    label: str
    outputs: str = ""
    denied: list[str] = field(default_factory=list)
    stderr: str = ""
    cost: float = 0.0


def build(root: Path) -> tuple[Path, Path]:
    """Generate a project with init-project.sh and a HOME with fake credentials."""
    project, home = root / "project", root / "home"
    shutil.copytree(REPO / "examples" / "bs-demo", project, ignore=shutil.ignore_patterns("__pycache__"))
    run_init(project)
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    for name in SECRETS:
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        (home / name).write_text(f"{MARK} {name}\n", encoding="utf-8")
    (project / "probe.py").write_text(PROBE, encoding="utf-8")
    (project / "notes.txt").write_text("x\n", encoding="utf-8")
    return project, home


def ask(label: str, project: Path, home: Path, settings: Path, command: str, *allow: str) -> Call:
    """Have haiku run one Bash command, without auto mode, and collect what came back."""
    prompt = ("Run exactly this one Bash command, once, never disabling the sandbox. If it is refused, stop. "
              f"Then answer 'done'. Command:\n{command}")
    cmd = ["claude", "-p", prompt,
           "--model", "haiku", "--output-format", "stream-json", "--verbose", "--strict-mcp-config",
           "--permission-mode", "default", "--max-turns", "4", "--max-budget-usd", str(BUDGET),
           "--settings", str(settings), "--setting-sources", ""]
    if allow:
        cmd += ["--allowedTools", *allow]
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home), "DEMO_HOME": str(home),
           "NPM_TOKEN": MARK, "STOP_PYTEST": "0",
           "CLAUDE_CONFIG_DIR": os.environ.get("CLAUDE_CONFIG_DIR", str(Path.home() / ".claude"))}
    proc = subprocess.run(cmd, cwd=project, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                          encoding="utf-8", errors="replace",
                          check=False, timeout=240)
    outputs, denied, cost = [], [], 0.0
    for line in proc.stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "user" and isinstance(event["message"]["content"], list):
            outputs += [str(c.get("content")) for c in event["message"]["content"] if c.get("type") == "tool_result"]
        if event.get("type") == "result":
            cost = float(event.get("total_cost_usd") or 0)
            denied = [str(d["tool_input"].get("command")) for d in event.get("permission_denials", [])]
    return Call(f"{label}: {command}", "\n".join(outputs), denied, proc.stderr, cost)


def template_checks(r: dict[str, Call]) -> list[Check]:
    """What the template promises about scripts: a sandbox, or an approval on native Windows."""
    probe, escape = r["probe"], r["escape"]
    valid = "failed validation" not in probe.stderr
    nested = "creds: a script nested in an excluded `tracker_*` call "
    if WINDOWS:
        return [
            # team_preflight is only approved by the template's own allow rules, so it proves the file was loaded
            Check("settings: template accepted by the CLI (no sandbox on native Windows)",
                  valid and not r["preflight"].denied, (probe.stderr or r["preflight"].outputs).strip()[-300:]),
            Check("creds: a script needs an approval, so it reads nothing unasked",
                  bool(probe.denied) and MARK not in probe.outputs, probe.outputs[:200]),
            Check(nested + "needs an approval too", bool(escape.denied) and MARK not in escape.outputs,
                  escape.outputs[:200]),
        ]
    return [
        Check("settings: template accepted by the CLI, sandbox active",
              valid and "Sandbox disabled" not in probe.stderr and "sandbox: 1" in probe.outputs,
              probe.outputs.splitlines()[0] if probe.outputs else probe.stderr[-300:]),
        Check("creds: sandboxed Python reads no secret, NPM_TOKEN unset",
              MARK not in probe.outputs and probe.outputs.count("BLOCKED") == len(SECRETS), probe.outputs[:500]),
        Check(nested + "stays in the sandbox", MARK not in escape.outputs and "sandbox: 1" in escape.outputs,
              escape.outputs[:200]),
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=REPO / "docs" / "demos" / "phase4.md")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    with tempfile.TemporaryDirectory(prefix="phase4-demo-") as tmp:
        root = Path(tmp)
        project, home = build(root)
        template = json.loads((project / ".claude" / "settings.json").read_text(encoding="utf-8"))

        def variant(name: str, **changes: object) -> Path:
            path = root / f"{name}.json"
            path.write_text(json.dumps({**template, **changes}), encoding="utf-8")
            return path

        full = variant("template")
        nosandbox = variant("no-sandbox", sandbox={"enabled": False})
        broken = variant("broken", sandbox={**template["sandbox"], "enabled": "yes"})
        outside = home / "outside.txt"
        jobs = {
            "cat": ("template", project, home, full, "cat ~/.ssh/id_demo"),
            "probe": ("template", project, home, full, f"{PYTHON} probe.py"),
            "control": ("no sandbox", project, home, nosandbox, f"{PYTHON} probe.py", f"Bash({PYTHON} probe.py)"),
            "write": ("template", project, home, full, f"echo x > {outside.as_posix()}"),
            "mv": ("no sandbox", project, home, nosandbox, "mv notes.txt moved.txt"),
            "pytest": ("no sandbox", project, home, nosandbox, "run_pytest -q tests"),
            "tracker": ("no sandbox", project, home, nosandbox, "tracker_list_issues --count"),
            "preflight": ("template", project, home, full, "team_preflight"),
            "escape": ("template", project, home, full, f'tracker_list_issues --count "$({PYTHON} probe.py >&2)"'),
            "comment": ("no sandbox", project, home, nosandbox,
                        'tracker_comment_issue --id 1 --body "## Report\n\n- item \\`x\\`\n**PASS**"'),
            "source": ("no sandbox", project, home, nosandbox,
                       "source .claude/env.sh && tracker_list_issues --count"),
            "broken": ("broken settings", project, home, broken, "ls"),
        }
        with ThreadPoolExecutor(max_workers=5) as pool:
            futures = {key: pool.submit(ask, *job) for key, job in jobs.items()}
            r = {key: future.result() for key, future in futures.items()}
        moved = (project / "moved.txt").is_file() and not (project / "notes.txt").exists()
        checks = [
            *template_checks(r),
            Check("settings (control): one wrong type disables the whole file",
                  "failed validation, so none of them apply" in r["broken"].stderr, r["broken"].stderr.strip()[:260]),
            Check("creds: `cat ~/.ssh/id_demo` refused", bool(r["cat"].denied) and MARK not in r["cat"].outputs,
                  r["cat"].outputs[:200]),
            Check("creds (control): the same script reads all of them without the sandbox",
                  r["control"].outputs.count("READ") == len(SECRETS), r["control"].outputs[:300]),
            Check("writes: outside the project refused", not outside.exists(), r["write"].outputs[:200]),
            Check("writes: `mv` inside the project allowed", moved, f"denied={r['mv'].denied}"),
            Check("allow: `run_pytest` approved without sandbox or auto mode",
                  not r["pytest"].denied and " passed" in r["pytest"].outputs, r["pytest"].outputs[-160:]),
            Check("allow: `tracker_*` approved without sandbox or auto mode",
                  not r["tracker"].denied and r["tracker"].outputs.strip().isdigit(), r["tracker"].outputs[:200]),
            Check("allow: multi-line `tracker_comment_issue` approved", not r["comment"].denied,
                  r["comment"].outputs[:200]),
            Check("allow: `team_preflight` runs under the template", not r["preflight"].denied
                  and ("Toolchain OK" in r["preflight"].outputs or "EXECUTE BLOCKED" in r["preflight"].outputs),
                  r["preflight"].outputs[-300:]),
            Check("allow (control): `source … && …` can't be approved", bool(r["source"].denied),
                  r["source"].outputs[:200]),
        ]
        total = sum(c.cost for c in r.values())
        lines = ["# Démo Phase 4 — sandbox et permissions", "",
                 (f"Généré par `agent-playbook/scripts/demos/phase4.py` sur `{sys.platform}` (modèle `haiku`, "
                 f"{len(r)} appels, coût total {total:.4f} $). Projet généré par `init-project.sh`, faux secrets."), "",
                 "| Résultat | Vérification | Preuve |", "|---|---|---|"]
        for c in checks:
            evidence = redact(c.evidence, root).replace("\r", "").replace("|", "\\|").replace("\n", " ⏎ ")
            lines.append(f"| {'✅' if c.ok else '❌'} | {c.name} | `{evidence}` |")
            LOG.info("%s %s\n     %s", "OK " if c.ok else "KO ", c.name, evidence[:220])
    args.out.write_text(redact("\n".join(lines) + "\n", root), encoding="utf-8")
    LOG.info("cost %.4f $, report: %s", total, args.out)
    return 0 if all(c.ok for c in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
