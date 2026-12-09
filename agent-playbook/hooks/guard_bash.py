"""PreToolUse guard for the agent team's Bash calls.

Claude Code runs this before every Bash tool call made by an agent whose
frontmatter wires it in (see scripts/build-prompts.sh). It reads the hook
payload as JSON on stdin and either stays silent (allow), or prints a
PreToolUse decision ("deny" or "ask") with a reason the agent can act on.

This is a seatbelt, not a sandbox: it stops the team's documented rules from
being broken by accident ("never push", "never call gh/az directly"), not a
determined adversary. Real isolation belongs to permissions and the sandbox.

Usage (from a hook):  guard_bash.py --role <agent-name>
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Literal

Decision = Literal["deny", "ask"]

# Roles allowed to call the platform CLIs directly and to push (after asking).
# Every other role — including unknown ones — gets the strict policy.
PLATFORM_ROLES = frozenset({"oncall-engineer"})

TRACKER_CLIS = frozenset({"gh", "az"})
# Words that run the next word as a command: `sudo gh …`, `env X=1 az …`.
COMMAND_PREFIXES = frozenset({"sudo", "env", "command", "exec", "time", "nohup", "nice", "builtin", "xargs"})
SHELLS = frozenset({"bash", "sh", "zsh", "dash"})
SEPARATORS = frozenset({";", "&&", "||", "|", "&", "(", ")", "\n", "|&", ";;"})
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
HEREDOC_START = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")
DANGEROUS_RM_TARGETS = frozenset({"/", "/*", "~", "~/", "~/*", ".", "./", "..", "../", "*", "$HOME"})


@dataclass(frozen=True)
class Verdict:
    """A blocking or confirming decision for one Bash command."""

    decision: Decision
    reason: str


def strip_heredocs(command: str) -> str:
    """Drop heredoc bodies: they are data (issue bodies, reports), not commands."""
    out: list[str] = []
    delimiter: str | None = None
    for line in command.split("\n"):
        if delimiter is not None:
            if line.strip() == delimiter:
                delimiter = None
            continue
        out.append(line)
        match = HEREDOC_START.search(line)
        if match:
            delimiter = match.group(2)
    return "\n".join(out)


def tokenize(command: str) -> list[str]:
    """Split a shell command into words and control operators."""
    text = strip_heredocs(command).replace("`", " ; ").replace("$(", " ( ")
    lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|()\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    return list(lexer)


def segments(tokens: Iterable[str]) -> Iterator[list[str]]:
    """Yield simple commands, split on control operators."""
    current: list[str] = []
    for tok in tokens:
        if tok in SEPARATORS or set(tok) <= set(";&|()\n"):
            if current:
                yield current
            current = []
        else:
            current.append(tok)
    if current:
        yield current


def program(word: str) -> str:
    """Normalise `/usr/bin/gh`, `gh.exe`, `az.cmd` to the bare program name."""
    name = word.replace("\\", "/").rsplit("/", 1)[-1].lower()
    for suffix in (".exe", ".cmd", ".bat"):
        if name.endswith(suffix):
            return name[: -len(suffix)]
    return name


def strip_prefixes(words: list[str]) -> list[str]:
    """Skip env assignments and wrapper commands to reach the real program."""
    i = 0
    while i < len(words):
        word = words[i]
        if ASSIGNMENT.match(word):
            i += 1
        elif program(word) in COMMAND_PREFIXES:
            i += 1
            while i < len(words) and words[i].startswith("-"):
                i += 1  # wrapper flags, e.g. `sudo -E`, `xargs -0`
        else:
            break
    return words[i:]


def check_git(args: list[str], role: str) -> Verdict | None:
    """Rules for `git <subcommand> …`."""
    # Skip global options such as `git -C dir` / `git --no-pager`.
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in ("-C", "-c") else 1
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
    if sub in ("checkout", "restore") and any(a in (".", "*", ":/") for a in rest):
        return Verdict("ask", "This discards uncommitted changes in the whole tree. Confirm it's intended.")
    return None


def check_rm(args: list[str]) -> Verdict | None:
    """Block recursive force-removal of the root, home, or the whole project."""
    flags = "".join(a.lstrip("-") for a in args if a.startswith("-") and not a.startswith("--"))
    recursive = "r" in flags.lower() or "--recursive" in args
    targets = [a for a in args if not a.startswith("-")]
    if recursive and any(t.rstrip() in DANGEROUS_RM_TARGETS or t.startswith("/*") for t in targets):
        return Verdict("deny", "Recursive delete of /, ~, . or * is never part of a task. Delete specific paths.")
    return None


def check_segment(words: list[str], role: str, depth: int = 0) -> Verdict | None:
    """Check one simple command (recursing into `bash -c '…'`)."""
    words = strip_prefixes(words)
    if not words:
        return None
    prog, args = program(words[0]), words[1:]

    if prog in TRACKER_CLIS and role not in PLATFORM_ROLES:
        return Verdict(
            "deny",
            f"Agents call the tracker through `tracker_*` verbs, never `{prog}` directly "
            "(source .claude/env.sh first). If no verb covers what you need, stop and report it.",
        )
    if prog == "git":
        return check_git(args, role)
    if prog == "rm":
        return check_rm(args)
    if prog in SHELLS and "-c" in args and depth < 3:
        idx = args.index("-c")
        if idx + 1 < len(args):
            return check_command(args[idx + 1], role, depth + 1)
    return None


def check_command(command: str, role: str, depth: int = 0) -> Verdict | None:
    """Return the strictest verdict across every simple command in `command`."""
    try:
        tokens = tokenize(command)
    except ValueError:
        # Unbalanced quotes etc. Don't guess: make a human look at it.
        return Verdict(
            "ask",
            "The guard could not parse this command (unbalanced quotes?). Confirm it's safe, "
            "or rewrite it more simply.",
        )
    asked: Verdict | None = None
    for seg in segments(tokens):
        verdict = check_segment(seg, role, depth)
        if verdict and verdict.decision == "deny":
            return verdict
        asked = asked or verdict
    return asked


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--role", required=True, help="agent name, e.g. software-engineer")
    role = parser.parse_args(argv).role

    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError as exc:
        print(f"guard-bash: malformed hook input ({exc}); blocking to be safe.", file=sys.stderr)
        return 2
    if payload.get("tool_name") != "Bash":
        return 0
    command = (payload.get("tool_input") or {}).get("command") or ""

    verdict = check_command(command, role)
    if verdict is None:
        return 0
    json.dump(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": verdict.decision,
                "permissionDecisionReason": f"[guard:{role}] {verdict.reason}",
            }
        },
        sys.stdout,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
