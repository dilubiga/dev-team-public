"""PreToolUse guard for the agent team's Bash calls (per role).

Registered once in .claude/settings.json (a plugin's agents ignore frontmatter
hooks). The role comes from the payload's ``agent_type``; any other session or
agent is left alone. It stays silent (allow), or prints a PreToolUse decision ("deny" or "ask")
with a reason the agent can act on. Policies:

- every role: no force push / reset --hard / clean -f / --no-verify, no
  recursive delete of / ~ . *, no reading credential files through Bash
  (the sandbox hides them on macOS/Linux/WSL2, not on native Windows);
- team roles: no direct `gh` / `az` (use `tracker_*`), no `git push`, no
  `git commit` (the orchestrator commits, after the human's approval);
- every role: files changed through the shell (`>`, `sed -i`, `mv`, `rm`, `cp`,
  `tee`...) obey the role's scope in .claude/write-scopes.json, like Write/Edit;
- oncall-engineer: may use `gh` / `az`; `git push` asks the human;
- product-manager, technical-writer: allow-list only (env, tracker verbs,
  read-only git and file inspection). They have no other execution rights.
- supply chain (Shai-Hulud-style worms): nobody publishes packages or
  manages registry tokens (`npm publish`, `npm token`, `twine upload`, …),
  nobody pipes a download into a shell; installing dependencies or running
  a package runner (`npm install`, `pip install`, `npx`, `uvx`, …) is denied
  to team roles and asks the human for oncall-engineer. Install scripts of a
  freshly compromised package run with the agent's credentials.

This hook never allows anything: it only denies or asks. A program that writes
files itself (`python -c`, a formatter) is out of reach. It is a seatbelt, not a sandbox.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from _hooklib import (
    UnparseableCommand,
    Verdict,
    emit_pretooluse,
    in_another_checkout,
    program,
    project_dir,
    read_payload,
    relative_to_project,
    simple_commands,
    split_redirects,
    team_role,
)
from guard_oracle import write_targets
from guard_write_scope import BadScopes, Scope, load_scope

# Roles allowed to call the platform CLIs directly, to commit, and to push (after asking).
PLATFORM_ROLES = frozenset({"oncall-engineer"})
# Roles without general execution rights: only ALLOWED_PROGRAMS run.
ALLOWLIST_ROLES = frozenset({"product-manager", "technical-writer"})

TRACKER_CLIS = frozenset({"gh", "az"})
DANGEROUS_RM_TARGETS = frozenset({"/", "/*", "~", "~/", "~/*", ".", "./", "..", "../", "*", "$HOME"})

ALLOWED_PROGRAMS = frozenset(
    {"cd", "pwd", "ls", "cat", "head", "tail", "wc", "grep", "rg", "find", "echo", "printf",
     "test", "[", "true", "false", "exit", "date", "check_toolchain", "team_preflight", "sort", "uniq", "diff"}
)
# `sed -n 1,5p file`: printing a range only. Any other script (s///, w, e) could write or run.
PRINT_RANGE = re.compile(r"^(?:\d+|\$)(?:,(?:\d+|\$))?p$")
READ_ONLY_GIT = frozenset({"status", "diff", "log", "show", "rev-parse", "ls-files", "blame", "branch"})

# git subcommands that create commits.
COMMITTING = frozenset({"commit", "merge", "cherry-pick", "revert", "rebase", "am"})
# Generated, git-ignored folders at the project root: clearing them is not a write to the project.
GENERATED = frozenset({".venv", "venv", "node_modules", "build", "dist", "htmlcov", "logs", ".pytest_cache",
                       ".ruff_cache", ".mypy_cache", "__pycache__", ".coverage"})

CREDENTIAL_PATH = re.compile(
    r"(^|[/~=])\.ssh(/|$)(?!known_hosts)"
    r"|(^|[/~=])\.(aws|azure|gnupg|okta|snowflake)(/|$)"
    r"|\.config/(gcloud|gh)(/|$)"
    r"|(^|[/~=])\.claude\.json$|(^|/)\.claude/\.credentials\.json$"
    r"|(^|/)\.vault-token$|(^|/)\.terraformrc$|\.terraform\.d/credentials"
    r"|(^|/)\.netrc$|(^|/)\.git-credentials$|(^|/)\.pypirc$"
    # Home only: a project's own .npmrc holds settings, not tokens.
    r"|^(~|\$HOME|\$\{HOME\}|(/[a-z])?/(home|Users)/[^/]+|[A-Za-z]:/Users/[^/]+|/root)/\.npmrc$"
    r"|(^|/)\.docker/config\.json$|(^|[/~=])\.kube(/|$)"
    r"|AppData/Roaming/(gcloud|GitHub CLI)(/|$)"
    r"|(^|/)\.env(\.(?!example$|sample$|template$)[^/]+)?$"
)


def check_git(args: list[str], role: str) -> Verdict | None:
    """Rules for `git <subcommand> …`."""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in ("-C", "-c") else 1  # global options: git -C dir, git --no-pager
    if i >= len(args):
        return None
    sub, rest = args[i], args[i + 1 :]

    if sub == "push":
        forced = any(
            a in ("--force", "-f", "--force-with-lease", "--mirror", "--delete", "-d")
            or a.startswith(("+", "--force-with-lease="))
            or (a.startswith(":") and len(a) > 1)
            for a in rest
        )
        if forced:
            return Verdict(
                "deny",
                "Force pushes, mirror pushes and remote branch deletion are never done by an agent. "
                "Stop and report to the ideator instead.",
            )
        if role in PLATFORM_ROLES:
            return Verdict("ask", "Pushing publishes code: the ideator confirms every push (PROCESS.md, Gate 3).")
        return Verdict(
            "deny",
            f"The {role} agent never pushes. Pushing is the ideator's call (PROCESS.md, Gate 3): "
            "finish your step and report; the human approves and pushes.",
        )
    if sub == "reset" and "--hard" in rest:
        return Verdict(
            "deny",
            "`git reset --hard` discards work irrecoverably. Use `git stash` or a new commit, "
            "or stop and ask the ideator.",
        )
    short_flags = "".join(a[1:] for a in rest if a.startswith("-") and not a.startswith("--"))
    if sub == "clean" and ("f" in short_flags or "--force" in rest):
        return Verdict("deny", "`git clean -f` deletes untracked files irrecoverably. Remove specific files instead.")
    if sub == "commit" and ("--no-verify" in rest or "n" in short_flags):
        return Verdict(
            "deny",
            "Commit hooks are part of the quality gate; `--no-verify` is not allowed. "
            "Fix what the hook reports instead.",
        )
    if sub in COMMITTING and role not in PLATFORM_ROLES:
        return Verdict(
            "deny",
            f"The {role} agent never commits (`git {sub}`). Leave the changes uncommitted and report: the "
            "orchestrator commits after PM acceptance and the human's approval.",
        )
    if sub in ("checkout", "restore") and any(a in (".", "*", ":/") for a in rest):
        return Verdict("ask", "This discards uncommitted changes in the whole tree. Confirm it's intended.")
    return None


def check_rm(args: list[str]) -> Verdict | None:
    """Block recursive removal of the root, home, or the whole project."""
    flags = "".join(a.lstrip("-") for a in args if a.startswith("-") and not a.startswith("--"))
    recursive = "r" in flags.lower() or "--recursive" in args
    targets = [a for a in args if not a.startswith("-")]
    if recursive and any(t.rstrip() in DANGEROUS_RM_TARGETS or t.startswith("/*") for t in targets):
        return Verdict("deny", "Recursive delete of /, ~, . or * is never part of a task. Delete specific paths.")
    return None


# ── Supply chain ─────────────────────────────────────────────────────────────
# program → subcommands that install, update, fetch-and-run or publish code.
# None = the program itself fetches and runs a package (npx, uvx, …).
INSTALLERS: dict[str, frozenset[str] | None] = {
    "npm": frozenset({"install", "i", "in", "ins", "inst", "add", "ci", "update", "up", "upgrade", "exec", "x",
                      "rebuild", "link", "install-test", "it"}),
    "pnpm": frozenset({"install", "i", "add", "update", "up", "upgrade", "dlx", "exec", "rebuild", "link"}),
    "yarn": frozenset({"install", "add", "up", "upgrade", "dlx", "exec", "link"}),
    "bun": frozenset({"install", "i", "add", "update", "x", "link"}),
    "pip": frozenset({"install", "download", "wheel"}),
    "pip3": frozenset({"install", "download", "wheel"}),
    "${pip}": frozenset({"install", "download", "wheel"}),  # program() lowercases ${PIP}
    "$pip": frozenset({"install", "download", "wheel"}),
    "uv": frozenset({"add", "sync", "pip", "tool", "run"}),
    "poetry": frozenset({"add", "install", "update", "sync"}),
    "pipx": frozenset({"install", "run", "upgrade", "inject"}),
    "conda": frozenset({"install", "update", "create"}),
    "mamba": frozenset({"install", "update", "create"}),
    "gem": frozenset({"install", "update"}),
    "cargo": frozenset({"install", "add"}),
    "go": frozenset({"install", "get"}),
    "npx": None, "pnpx": None, "bunx": None, "uvx": None,
}
PUBLISHERS: dict[str, frozenset[str]] = {
    "npm": frozenset({"publish", "token", "login", "adduser", "add-user", "owner", "dist-tag", "deprecate",
                      "unpublish", "access", "trust"}),
    "pnpm": frozenset({"publish"}),
    "yarn": frozenset({"publish", "npm"}),
    "bun": frozenset({"publish"}),
    "twine": frozenset({"upload", "register"}),
    "uv": frozenset({"publish"}),
    "poetry": frozenset({"publish"}),
    "gem": frozenset({"push"}),
    "cargo": frozenset({"publish", "login"}),
}
LOCKED_FLAGS = frozenset({"--locked", "--frozen", "--offline"})
PYTHONS = frozenset({"run_py", "python", "python3", "py", "${py}", "$py"})
PIPE_TO_SHELL = re.compile(
    r"\b(?:curl|wget|iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\b[^|;&]*\|\s*(?:sudo\s+)?"
    r"(?:(?:ba|z|da|k)?sh|python3?|node|perl|ruby|iex|Invoke-Expression|pwsh|powershell)\b",
    re.IGNORECASE,
)
SUPPLY_CHAIN_NOTE = (
    "Supply-chain rule (Shai-Hulud-style worms run install scripts with your credentials, then publish "
    "themselves): "
)


def subcommand(args: list[str]) -> str:
    """First non-option argument (`npm --silent install x` → install)."""
    return next((a for a in args if not a.startswith("-")), "")


def check_supply_chain(prog: str, args: list[str], role: str) -> Verdict | None:
    """Deny publishing for everyone; installs and package runners only for on-call, after asking."""
    if prog in PYTHONS and len(args) >= 2 and args[0] == "-m" and args[1] in ("pip", "uv", "pipx", "twine"):
        prog, args = args[1], args[2:]
    sub = subcommand(args)
    if sub in PUBLISHERS.get(prog, frozenset()):
        return Verdict("deny", SUPPLY_CHAIN_NOTE + f"agents never publish packages or manage registry "
                       f"credentials (`{prog} {sub}`). A human does it from a clean machine.")
    if prog not in INSTALLERS:
        return None
    subs = INSTALLERS[prog]
    bare_yarn = prog == "yarn" and not sub  # plain `yarn` installs
    if subs is not None and sub not in subs and not bare_yarn:
        return None
    if prog == "uv" and sub in ("run", "sync") and any(a in LOCKED_FLAGS for a in args):
        return None  # installs only what the reviewed uv.lock pins
    what = f"`{prog}{' ' + sub if sub else ''}`"
    if role in PLATFORM_ROLES:
        return Verdict("ask", SUPPLY_CHAIN_NOTE + f"{what} fetches code from a registry. Confirm the package, "
                       "the exact version and that it is older than the team's release cooldown.")
    return Verdict("deny", SUPPLY_CHAIN_NOTE + f"the {role} agent does not install or fetch-and-run packages "
                   f"({what}). Report the dependency you need; a human or on-call adds it, pinned.")


def read_only_sed(args: list[str]) -> bool:
    """`sed -n <range>p <files>`: the only sed a read-only role needs to page through a file."""
    if "-n" not in args:
        return False
    scripts = [a for a in args if not a.startswith("-")][:1]
    others = [a for a in args if a.startswith("-") and a != "-n"]
    return bool(scripts) and not others and bool(PRINT_RANGE.match(scripts[0]))


def check_allowlisted(prog: str, args: list[str], role: str) -> Verdict | None:
    """PM / tech-writer: only environment, tracker and read-only inspection commands."""
    if prog in ("source", ".") and args and args[0].replace("\\", "/").endswith(".claude/env.sh"):
        return None
    if prog.startswith("tracker_") or prog in ALLOWED_PROGRAMS:
        if prog == "find" and any(a in ("-exec", "-execdir", "-delete", "-ok") for a in args):
            return Verdict("deny", f"The {role} agent may inspect files with find, not run or delete through it.")
        return None
    if prog == "sed" and read_only_sed(args):
        return None
    if prog == "git":
        sub = next((a for a in args if not a.startswith("-")), "")
        if sub in READ_ONLY_GIT and not (sub == "branch" and any(a in ("-d", "-D", "-m", "-M") for a in args)):
            return None
    return Verdict(
        "deny",
        f"The {role} agent has no execution rights beyond `tracker_*` verbs and "
        f"read-only inspection (`{prog}` is not one of them). Write files with the Write/Edit tools; "
        "ask the orchestrator for anything else.",
    )


def check_words(words: list[str], role: str) -> Verdict | None:
    """Check one simple command (program first)."""
    prog, args = program(words[0]), words[1:]

    if any(CREDENTIAL_PATH.search(a.replace("\\", "/")) for a in args):
        return Verdict(
            "deny",
            "Credential files (~/.ssh, ~/.aws, gcloud, Azure, GnuPG, .env, …) are never read by agents. "
            "If a task seems to need a secret, stop and ask the ideator.",
        )
    supply = check_supply_chain(prog, args, role)
    if supply is not None and (supply.decision == "deny" or role not in ALLOWLIST_ROLES):
        return supply
    if role in ALLOWLIST_ROLES:
        return check_allowlisted(prog, args, role)
    if prog in TRACKER_CLIS and role not in PLATFORM_ROLES:
        return Verdict(
            "deny",
            f"Agents call the tracker through `tracker_*` verbs, never `{prog}` directly "
            "(loaded from .claude/env.sh). If no verb covers what you need, stop and report it.",
        )
    if prog == "git":
        return check_git(args, role)
    if prog == "rm":
        return check_rm(args)
    return None


def check_command(command: str, role: str) -> Verdict | None:
    """Return the strictest verdict across every simple command in `command`."""
    if PIPE_TO_SHELL.search(command):
        return Verdict("deny", SUPPLY_CHAIN_NOTE + "a download is never piped into an interpreter. Download, "
                       "read and pin it, or ask a human.")
    try:
        commands = list(simple_commands(command))
    except UnparseableCommand:
        return Verdict(
            "ask",
            "The guard could not parse this command (unbalanced quotes?). Confirm it's safe, "
            "or rewrite it more simply.",
        )
    asked: Verdict | None = None
    for words in commands:
        verdict = check_words(words, role)
        if verdict and verdict.decision == "deny":
            return verdict
        asked = asked or verdict
    return asked


def scoped_targets(words: list[str]) -> set[str]:
    """Files a simple command writes, without git's branch names and unstaging."""
    redirects = split_redirects(words)[1]
    if program(words[0]) == "git":
        args = split_redirects(words[1:])[0]
        sub = subcommand(args)
        writes = sub in ("rm", "mv", "restore") or (sub == "checkout" and "--" in args)
        if not writes or (sub == "restore" and "--staged" in args and "--worktree" not in args):
            return set(redirects)
    return {t for t in (*redirects, *write_targets(words)) if t}


def check_scope(command: str, root: Path, cwd: Path, scope: Scope) -> str | None:
    """Return why `command` writes outside the role's scope, or None.

    A target outside the project (/tmp, /dev/null) or in a variable the hook
    cannot resolve is not judged here.
    """
    try:
        commands = list(simple_commands(command))
    except UnparseableCommand:
        return None  # check_command already asks
    for words in commands:
        if program(words[0]) == "cd" and len(words) > 1:
            cwd = cwd / words[1]
            continue
        for target in sorted(scoped_targets(words)):
            if target[0] in "$ \n":  # `$TMP`, or a quoted text such as "> note"
                rel = relative_to_project(target, root, cwd) if target[0] == "$" else None
                if rel is None or "$" in rel:
                    continue
            else:
                rel = relative_to_project(target, root, cwd)
            if rel is None and in_another_checkout(target, root, cwd):
                return f"`{target}` belongs to another checkout: this task's files are under {root.as_posix()}"
            if rel is None or rel.split("/")[0] in GENERATED or "__pycache__" in rel.split("/"):
                continue
            reason = scope.refusal(rel)
            if reason:
                return reason
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Per-role PreToolUse guard for Bash.")
    parser.add_argument("--role", help="fixed role (agent files generated before 2026-12-28); default: agent_type")
    fixed_role = parser.parse_args(argv).role

    payload = read_payload()
    role = fixed_role or team_role(payload)
    if payload.get("tool_name") != "Bash" or role is None:
        return 0
    command = (payload.get("tool_input") or {}).get("command") or ""
    verdict = check_command(command, role)
    if verdict is None or verdict.decision != "deny":
        root = project_dir(payload)
        try:
            reason = check_scope(command, root, Path(payload.get("cwd") or root), load_scope(root, role))
        except BadScopes as exc:
            reason = f"{exc}; a human must fix it"
        if reason:
            verdict = Verdict("deny", f"{reason}. Report what needs changing instead.")
    if verdict is not None:
        emit_pretooluse(verdict, f"guard:{role}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
