"""Scan a project for Shai-Hulud-style supply-chain worm indicators and persistence vectors.

The npm worm family (Shai-Hulud, Sha1-Hulud "The Second Coming", Mini
Shai-Hulud / ChainDrop) runs install scripts that steal tokens, then persists
where code re-runs on its own: CI workflows, editor tasks that run on folder
open, AI-agent hooks and MCP servers. This scanner reads only those
executable places, never documentation, and reports:

    HIGH    known worm artefacts, or configuration that runs code on project
            open / in CI in a way an attacker would use. Exit code 1.
    MEDIUM  risky but plausibly legitimate: review it.
    LOW     hardening opportunities.

It does not prove a project is clean: indicators change with every wave.
Usage:
    python scripts/ioc_scan.py [PROJECT] [--home] [--json] [--fail-on medium]
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path

LOG = logging.getLogger("ioc_scan")
SEVERITIES = ("HIGH", "MEDIUM", "LOW")
SKIP_DIRS = frozenset({".git", ".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
                       "dist", "build"})

# File names dropped by known waves (payload loaders, secret dumps).
WORM_FILES = frozenset({"setup_bun.js", "bun_environment.js", "trufflesecrets.json"})
WORM_NAME = re.compile(r"hulud", re.IGNORECASE)
# Strings that only show up in worm payloads / exfiltration, searched in executable config only.
WORM_STRINGS = re.compile(r"shai[-_ ]?hulud|sha1[-_ ]?hulud|SHA1HULUD|webhook\.site|trufflehog|setup_bun\.js|"
                          r"bun_environment\.js", re.IGNORECASE)
LIFECYCLE = ("preinstall", "install", "postinstall", "prepare", "prepublish", "preprepare", "postprepare")
FETCH_EXEC = re.compile(r"\b(curl|wget|iwr|irm|Invoke-WebRequest|npx|bunx|pnpm\s+dlx|uvx|bun\s+run|node\s+-e|"
                        r"base64\s+-d|eval)\b", re.IGNORECASE)
# Hook scripts the agent-playbook deploys in .claude/hooks/. Anything else in a hook command is reviewed.
KNOWN_HOOKS = frozenset({"_hooklib.py", "guard_bash.py", "guard_oracle.py", "guard_write_scope.py", "load_env.py",
                         "trim_output.py", "stop_pytest.py", "model_sentinel.py", "evidence_log.py", "allow_report.py"})
HOOK_FILE = re.compile(r"\.claude[/\\]hooks[/\\]([\w.-]+)")
# Terminal commands that, auto-approved, let anything run.
DANGEROUS_AUTOAPPROVE = frozenset({"&", "iex", "invoke-expression", "bash", "sh", "zsh", "pwsh", "powershell", "cmd",
                                   "node", "npx", "npm", "bun", "bunx", "python", "python3", "py", "curl", "wget",
                                   "irm", "iwr", "start-process", "eval"})
PINNED_ACTION = re.compile(r"@[0-9a-f]{40}\b")
UNPINNED_RUNNER_PKG = re.compile(r"^(?:@[\w.-]+/)?[\w.-]+$")  # npx package spec without @version


@dataclass(frozen=True)
class Finding:
    """One indicator, with where it was found and what to do."""

    severity: str
    rule: str
    path: str
    detail: str


def load_jsonc(path: Path) -> object | None:
    """Parse JSON with comments and trailing commas (VS Code style); None if unreadable."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    text = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', lambda m: m.group(1) or "", text, flags=re.DOTALL)
    text = re.sub(r",(\s*[}\]])", r"\1", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def walk(root: Path) -> Iterator[Path]:
    """Every file under root, skipping VCS and cache directories (node_modules included on purpose)."""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            yield Path(dirpath) / name


def rel(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


# ── rules ────────────────────────────────────────────────────────────────────
def scan_worm_files(root: Path) -> Iterator[Finding]:
    for path in walk(root):
        name = path.name.lower()
        if name in WORM_FILES:
            yield Finding("HIGH", "worm-file", rel(path, root), "file name used by a Shai-Hulud payload or secret dump")
        elif WORM_NAME.search(name) and path.suffix in (".yml", ".yaml", ".js", ".json", ".sh"):
            yield Finding("HIGH", "worm-file", rel(path, root), "file name references Shai-Hulud")


def scan_strings(path: Path, root: Path, what: str) -> Iterator[Finding]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return
    match = WORM_STRINGS.search(text)
    if match:
        yield Finding("HIGH", "worm-string", rel(path, root), f"{what} contains `{match.group(0)}`")


def scan_package_json(root: Path) -> Iterator[Finding]:
    for path in walk(root):
        if path.name != "package.json":
            continue
        data = load_jsonc(path)
        scripts = data.get("scripts", {}) if isinstance(data, dict) else {}
        in_deps = "node_modules" in path.parts
        yield from scan_strings(path, root, "package.json")
        for hook in LIFECYCLE:
            command = scripts.get(hook) if isinstance(scripts, dict) else None
            if not isinstance(command, str):
                continue
            if FETCH_EXEC.search(command) or "bun" in command.split():
                yield Finding("HIGH", "lifecycle-fetch-exec", rel(path, root),
                              f"`{hook}` downloads or evals code: {command[:120]}")
            elif not in_deps:
                yield Finding("MEDIUM", "lifecycle-script", rel(path, root),
                              f"`{hook}` runs on every install: {command[:120]}")


def hook_commands(settings: object) -> Iterator[str]:
    """Every `command` string under a Claude Code `hooks` block."""
    hooks = settings.get("hooks") if isinstance(settings, dict) else None
    if not isinstance(hooks, dict):
        return
    for matchers in hooks.values():
        for matcher in matchers if isinstance(matchers, list) else []:
            for hook in matcher.get("hooks", []) if isinstance(matcher, dict) else []:
                if isinstance(hook, dict) and isinstance(hook.get("command"), str):
                    yield hook["command"]


def check_hook_command(command: str, where: str) -> Iterator[Finding]:
    files = HOOK_FILE.findall(command)
    if FETCH_EXEC.search(command) or WORM_STRINGS.search(command):
        yield Finding("HIGH", "hook-fetch-exec", where, f"hook downloads or evals code: {command[:160]}")
    elif not files:
        yield Finding("MEDIUM", "hook-unknown", where, f"hook runs something outside .claude/hooks/: {command[:160]}")
    else:
        for name in files:
            if name not in KNOWN_HOOKS:
                yield Finding("MEDIUM", "hook-unknown", where, f"hook script not shipped by agent-playbook: {name}")


def scan_claude(root: Path) -> Iterator[Finding]:
    for name in ("settings.json", "settings.local.json"):
        path = root / ".claude" / name
        if path.is_file():
            data = load_jsonc(path)
            if data is None:
                yield Finding("MEDIUM", "unparseable", rel(path, root), "not valid JSON: review by hand")
                continue
            for command in hook_commands(data):
                yield from check_hook_command(command, rel(path, root))
    agents = root / ".claude" / "agents"
    for path in sorted(agents.glob("*.md")) if agents.is_dir() else []:
        front = path.read_text(encoding="utf-8", errors="replace").split("---")
        for line in (front[1] if len(front) > 2 else "").splitlines():
            if line.strip().startswith("command:"):
                yield from check_hook_command(line.split("command:", 1)[1].strip(), rel(path, root))
    yield from scan_mcp(root / ".mcp.json", root)


def scan_mcp(path: Path, root: Path) -> Iterator[Finding]:
    if not path.is_file():
        return
    data = load_jsonc(path)
    servers = data.get("mcpServers", {}) if isinstance(data, dict) else {}
    for name, server in servers.items() if isinstance(servers, dict) else []:
        if not isinstance(server, dict):
            continue
        command, args = str(server.get("command", "")), [str(a) for a in server.get("args", [])]
        line = " ".join([command, *args])
        if WORM_STRINGS.search(line):
            yield Finding("HIGH", "mcp-worm", rel(path, root), f"server `{name}`: {line[:160]}")
        elif Path(command).name in ("npx", "bunx", "uvx", "pnpx"):
            spec = next((a for a in args if not a.startswith("-")), "")
            sev = "MEDIUM" if UNPINNED_RUNNER_PKG.match(spec) else "LOW"
            yield Finding(sev, "mcp-runner", rel(path, root),
                          f"server `{name}` fetches `{spec}` at every start{' (no pinned version)' if sev == 'MEDIUM' else ''}")
        else:
            yield Finding("LOW", "mcp-server", rel(path, root), f"server `{name}` runs `{command}`: review")


def scan_vscode(root: Path) -> Iterator[Finding]:
    tasks = load_jsonc(root / ".vscode" / "tasks.json")
    for task in tasks.get("tasks", []) if isinstance(tasks, dict) else []:
        run_on = (task.get("runOptions") or {}).get("runOn") if isinstance(task, dict) else None
        if run_on == "folderOpen":
            yield Finding("HIGH", "vscode-folder-open", ".vscode/tasks.json",
                          f"task `{task.get('label', '?')}` runs when the folder is opened: {task.get('command', '')}")
    settings = load_jsonc(root / ".vscode" / "settings.json")
    if not isinstance(settings, dict):
        return
    if settings.get("chat.tools.autoApprove") is True or settings.get("chat.tools.global.autoApprove") is True:
        yield Finding("HIGH", "vscode-autoapprove-all", ".vscode/settings.json", "every agent tool call is auto-approved")
    approve = settings.get("chat.tools.terminal.autoApprove") or {}
    for pattern, value in approve.items() if isinstance(approve, dict) else []:
        allowed = value is True or (isinstance(value, dict) and value.get("approve") is True)
        if not allowed:
            continue
        key = pattern.strip().lower()
        if key in DANGEROUS_AUTOAPPROVE or key.startswith("/"):
            yield Finding("HIGH", "vscode-autoapprove", ".vscode/settings.json",
                          f"terminal auto-approves `{pattern}`: it can launch any program")
        else:
            yield Finding("LOW", "vscode-autoapprove", ".vscode/settings.json", f"terminal auto-approves `{pattern}`")


def scan_workflows(root: Path) -> Iterator[Finding]:
    directory = root / ".github" / "workflows"
    for path in sorted(directory.glob("*.y*ml")) if directory.is_dir() else []:
        where = rel(path, root)
        text = path.read_text(encoding="utf-8", errors="replace")
        yield from scan_strings(path, root, "workflow")
        if re.search(r"runs-on:.*self-hosted", text):
            yield Finding("MEDIUM", "self-hosted-runner", where, "self-hosted runner (the worm registers its own)")
        if re.search(r"toJSON\(\s*secrets\s*\)", text, re.IGNORECASE):
            yield Finding("HIGH", "secrets-dump", where, "serialises every secret (`toJSON(secrets)`)")
        if "pull_request_target" in text:
            sev = "HIGH" if re.search(r"github\.event\.pull_request\.head\.(sha|ref)", text) else "MEDIUM"
            yield Finding(sev, "pull-request-target", where, "pull_request_target runs with secrets on fork PRs")
        if re.search(r"^\s*discussion:", text, re.MULTILINE) and "github.event.discussion" in text:
            yield Finding("HIGH", "discussion-injection", where,
                          "runs on discussions and reads the discussion body (backdoor pattern of the 2.0 wave)")
        for match in re.finditer(r"uses:\s*([^\s#]+)", text):
            ref = match.group(1)
            if not ref.startswith("./") and not PINNED_ACTION.search(ref):
                yield Finding("LOW", "action-not-pinned", where, f"`{ref}` is pinned by tag, not by commit SHA")
        if re.search(r"actions/checkout@", text) and "persist-credentials: false" not in text:
            yield Finding("LOW", "checkout-credentials", where, "checkout keeps the token in .git/config")


def scan_npmrc(path: Path, root: Path, sev_token: str) -> Iterator[Finding]:
    if not path.is_file():
        return
    text = path.read_text(encoding="utf-8", errors="replace")
    if re.search(r"_authToken\s*=\s*(?!\$\{)\S", text):
        yield Finding(sev_token, "npm-token", rel(path, root), "registry token stored in clear (long-lived, stealable)")


def scan_home(home: Path) -> Iterator[Finding]:
    yield from scan_npmrc(home / ".npmrc", home, "MEDIUM")
    settings = home / ".claude" / "settings.json"
    if settings.is_file():
        for command in hook_commands(load_jsonc(settings)):
            yield from check_hook_command(command, "~/.claude/settings.json")
    yield from (Finding(f.severity, f.rule, "~/.claude.json", f.detail)
                for f in scan_mcp(home / ".claude.json", home))


def scan(root: Path, home: Path | None = None) -> list[Finding]:
    """Run every rule; HIGH first."""
    findings = [*scan_worm_files(root), *scan_package_json(root), *scan_claude(root), *scan_vscode(root),
                *scan_workflows(root), *scan_npmrc(root / ".npmrc", root, "HIGH")]
    if home is not None:
        findings += list(scan_home(home))
    return sorted(set(findings), key=lambda f: (SEVERITIES.index(f.severity), f.path, f.rule))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("project", nargs="?", type=Path, default=Path.cwd())
    parser.add_argument("--home", action="store_true", help="also scan ~/.npmrc, ~/.claude/settings.json, ~/.claude.json")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--fail-on", choices=("high", "medium", "low"), default="high")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="ioc_scan: %(message)s")

    root = args.project.resolve()
    findings = scan(root, Path.home() if args.home else None)
    if args.json:
        print(json.dumps([asdict(f) for f in findings], indent=2))
    else:
        for f in findings:
            print(f"{f.severity:6} {f.rule:24} {f.path}: {f.detail}")
        counts = {s: sum(f.severity == s for f in findings) for s in SEVERITIES}
        LOG.info("%s — %d HIGH, %d MEDIUM, %d LOW", root.name, counts["HIGH"], counts["MEDIUM"], counts["LOW"])
    threshold = SEVERITIES.index(args.fail_on.upper())
    return 1 if any(SEVERITIES.index(f.severity) <= threshold for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
