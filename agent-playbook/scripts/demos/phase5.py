"""Phase 5 demo: what MCP servers cost, who sees them, and what really blocks them.

A generated project gets a ``.mcp.json`` with a harmless local stdio server
exposing 10 tools. Everything runs on haiku in a throwaway folder.

    roles    each of the 7 roles sees 0 MCP tools (its ``tools:`` list filters them)
    block    which setting stops ``claude -p`` from starting a project's server
    context  tokens at startup, from ``/context``

Usage:
    python agent-playbook/scripts/demos/phase5.py [--before <old agent-playbook>] [--out docs/demos/phase5.md]
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from playbook_init import redact, run_init

LOG = logging.getLogger("demo.phase5")
REPO = Path(__file__).resolve().parents[3]
SERVER = '''import json, sys
for line in sys.stdin:
    msg = json.loads(line)
    if msg.get("id") is None:
        continue
    result = {}
    if msg["method"] == "initialize":
        result = {"protocolVersion": msg["params"]["protocolVersion"], "capabilities": {"tools": {}},
                  "serverInfo": {"name": "demo", "version": "1"}}
    elif msg["method"] == "tools/list":
        schema = {"type": "object", "properties": {"x": {"type": "string", "description": "value " * 20}}}
        result = {"tools": [{"name": f"tool_{k}", "description": "Demo tool. " * 20, "inputSchema": schema}
                            for k in range(10)]}
    print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}), flush=True)
'''


def generate(root: Path, name: str, playbook: Path) -> Path:
    """bs-demo code + files deployed by the given playbook's init-project.sh."""
    project = root / name
    shutil.copytree(REPO / "examples" / "bs-demo", project,
                    ignore=shutil.ignore_patterns("__pycache__", ".claude", "CLAUDE.md"))
    run_init(project, "quant-finance", playbook=playbook)
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    return project


def claude(project: Path, home: Path, prompt: str, *extra: str) -> tuple[list[dict], float]:
    cmd = ["claude", "-p", prompt, "--model", "haiku", "--setting-sources", "project", "--max-turns", "1",
           "--max-budget-usd", "0.10", "--output-format", "stream-json", "--verbose", *extra]
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home), "STOP_PYTEST": "0",
           "CLAUDE_CONFIG_DIR": os.environ.get("CLAUDE_CONFIG_DIR", str(Path.home() / ".claude"))}
    proc = subprocess.run(cmd, cwd=project, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                          encoding="utf-8", errors="replace",
                          check=False, timeout=240)
    events = []
    for line in proc.stdout.splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return events, sum(float(e.get("total_cost_usd") or 0) for e in events if e.get("type") == "result")


def mcp_view(events: list[dict]) -> tuple[str, int]:
    """(status of the demo server, number of its tools in the session)."""
    init = next((e for e in events if e.get("subtype") == "init"), {})
    status = next((s["status"] for s in init.get("mcp_servers", []) if s["name"] == "demo"), "absent")
    return status, sum(t.startswith("mcp__demo") for t in init.get("tools", []))


def context(events: list[dict]) -> dict[str, str]:
    """`/context` as {category: tokens}; the first row is the total."""
    text = json.dumps(events, ensure_ascii=False).replace("\\n", "\n")
    rows = dict(re.findall(r"^\| ([A-Z][^|]+?) \| ([\d.]+k?) \|", text, re.MULTILINE))
    total = re.search(r"\*\*Tokens:\*\* ([\d.]+k?)", text)
    return {"Total": total.group(1) if total else "?", **rows}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--before", type=Path, help="agent-playbook folder of an older checkout, for before/after")
    parser.add_argument("--out", type=Path, default=REPO / "docs" / "demos" / "phase5.md")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    with tempfile.TemporaryDirectory(prefix="phase5-demo-") as tmp:
        root = Path(tmp)
        home = root / "home"
        home.mkdir()
        bare = generate(root, "after", REPO / "agent-playbook")
        project = generate(root, "with-mcp", REPO / "agent-playbook")
        (project / "server.py").write_text(SERVER, encoding="utf-8")
        (project / ".mcp.json").write_text(
            json.dumps({"mcpServers": {"demo": {"command": "python", "args": ["server.py"]}}}), encoding="utf-8")
        roles = sorted(p.stem for p in (project / ".claude" / "agents").glob("*.md"))
        variants = {
            "`enableAllProjectMcpServers: false` (template)": (),
            "`disabledMcpjsonServers: [\"demo\"]`": ("--settings", '{"disabledMcpjsonServers":["demo"]}'),
            "`--strict-mcp-config`": ("--strict-mcp-config",),
        }
        projects = {"Projet actuel": bare, "Projet actuel + `.mcp.json` de 10 outils": project}
        if args.before:
            projects = {"Avant le rollout": generate(root, "before", args.before.resolve()), **projects}
        with ThreadPoolExecutor(max_workers=5) as pool:
            f_roles = {r: pool.submit(claude, project, home, "Reply: ok", "--agent", r) for r in roles}
            f_var = {v: pool.submit(claude, project, home, "Reply: ok", *a) for v, a in variants.items()}
            f_ctx = {n: pool.submit(claude, p, home, "/context") for n, p in projects.items()}
            by_role = {r: f.result() for r, f in f_roles.items()}
            by_var = {v: f.result() for v, f in f_var.items()}
            by_ctx = {n: f.result() for n, f in f_ctx.items()}

    ok = all(mcp_view(e) == ("connected", 0) for e, _ in by_role.values())
    ok &= mcp_view(by_var["`--strict-mcp-config`"][0]) == ("absent", 0)
    total = sum(c for group in (by_role, by_var, by_ctx) for _, c in group.values())
    lines = ["# Démo Phase 5 — MCP léger", "",
             (f"Généré par `agent-playbook/scripts/demos/phase5.py` sur `{sys.platform}` "
              f"(modèle `haiku`, coût total {total:.4f} $)."), "",
             "## Outils MCP vus par chaque rôle (serveur démo connecté, 10 outils)", "",
             "| Session | Serveur | Outils MCP visibles |", "|---|---|---|"]
    lines += [f"| `{r}` | {mcp_view(e)[0]} | {mcp_view(e)[1]} |" for r, (e, _) in by_role.items()]
    lines += ["", "## Ce qui bloque un serveur de `.mcp.json` avec `claude -p` (dossier non approuvé)", "",
              "| Réglage | Serveur | Outils MCP visibles |", "|---|---|---|"]
    lines += [f"| {v} | {mcp_view(e)[0]} | {mcp_view(e)[1]} |" for v, (e, _) in by_var.items()]
    views = {n: context(e) for n, (e, _) in by_ctx.items()}
    names = list(dict.fromkeys(k for v in views.values() for k in v))
    lines += ["", "## `/context` au démarrage de la session principale (tokens)", "",
              "| Catégorie | " + " | ".join(views) + " |", "|---" * (len(views) + 1) + "|"]
    lines += [f"| {k} | " + " | ".join(v.get(k, "–") for v in views.values()) + " |" for k in names]
    args.out.write_text(redact("\n".join(lines) + "\n", root), encoding="utf-8")
    LOG.info("%s", args.out.read_text(encoding="utf-8"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
