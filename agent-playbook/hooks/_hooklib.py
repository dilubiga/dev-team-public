"""Shared helpers for the agent team's hooks (stdlib only, Python 3.10+).

Hooks are plain Python scripts so they run the same way on Windows, macOS and
Linux: ``python "$CLAUDE_PROJECT_DIR/.claude/hooks/<hook>.py"``. Each one
imports this module from its own directory.

Payload shapes were captured from Claude Code 2.1.346 and are kept as test
fixtures in ``hooks/tests/payloads/``.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Literal

Decision = Literal["deny", "ask"]

# Words that run the next word as a command: `sudo gh …`, `env X=1 az …`.
COMMAND_PREFIXES = frozenset({"sudo", "env", "command", "exec", "time", "nohup", "nice", "builtin", "xargs"})
# Shell syntax in front of a command: `|| { echo …; exit 1; }`, `if gh …; then …; fi`.
KEYWORDS = frozenset({"{", "}", "!", "if", "then", "elif", "else", "fi", "while", "until", "do", "done"})
SHELLS = frozenset({"bash", "sh", "zsh", "dash"})
SEPARATORS = frozenset({";", "&&", "||", "|", "&", "(", ")", "\n", "|&", ";;"})
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
HEREDOC_START = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")
REDIRECT = re.compile(r"^(?:[0-9]*|&)>>?\|?(.*)$")  # >f  >>f  2>f  &>f  (target may be the next word)


# The team's agents. Any other session or agent is none of the role guards' business.
TEAM_ROLES = frozenset({"product-manager", "software-engineer", "tester", "qa-reviewer", "technical-writer",
                        "oncall-engineer", "refactoring-reviewer"})
PLUGIN_PREFIX = "dev-team:"
# Where Claude Code puts the worktree of an agent with `isolation: worktree`.
# Set when these hooks run from the dev-team plugin, None when they are copies in .claude/hooks/.
_HOME = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = _HOME if (_HOME / ".claude-plugin" / "plugin.json").is_file() else None
AGENT_WORKTREE = re.compile(r"^\.claude/worktrees/[^/]+/(?=.)")


@dataclass(frozen=True)
class Verdict:
    """A blocking or confirming decision for one tool call."""

    decision: Decision
    reason: str


class UnparseableCommand(ValueError):
    """The command could not be tokenized (unbalanced quotes, etc.)."""


# ── Payload I/O ──────────────────────────────────────────────────────────────
def read_payload() -> dict[str, Any]:
    """Read the hook payload from stdin. Exits 2 (block) on malformed input."""
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError as exc:
        print(f"hook: malformed hook input ({exc}); blocking to be safe.", file=sys.stderr)
        sys.exit(2)
    if not isinstance(payload, dict):
        print("hook: hook input is not a JSON object; blocking to be safe.", file=sys.stderr)
        sys.exit(2)
    return payload


def full_stdout(response: dict[str, Any]) -> str | None:
    """All of a Bash command's stdout, or None if part of it is out of reach.

    Above 30,000 characters (Claude Code 2.1.358), ``stdout`` only holds the beginning, without
    pytest's summary, and ``persistedOutputPath`` names the file that has everything.
    """
    path = response.get("persistedOutputPath")
    if not path:
        return response.get("stdout") or ""
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def project_dir(payload: dict[str, Any]) -> Path:
    """The project root: $CLAUDE_PROJECT_DIR, else the payload's cwd."""
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd") or os.getcwd()).resolve()


def team_project(root: Path) -> bool:
    """False in a project that enabled the plugin without setting it up (`/dev-team:init`).

    For the hooks that only help the team (test runs, logs). The guards never ask.
    """
    return PLUGIN_ROOT is None or (root / ".claude" / "project.env").is_file()


def in_plugin(path: str, root: Path, cwd: Path) -> bool:
    """True for a file of the installed plugin: its hooks and prompts are nobody's to change."""
    if PLUGIN_ROOT is None or PLUGIN_ROOT.is_relative_to(root):  # the second: working on the plugin itself
        return False
    expanded = os.path.expanduser(os.path.expandvars(path))
    return Path(os.path.normpath(cwd / expanded)).is_relative_to(PLUGIN_ROOT)


def in_another_checkout(path: str, root: Path, cwd: Path) -> bool:
    """For an agent whose project is a task's worktree: True for the main checkout and the other tasks."""
    if root.parent.name != "worktrees" or root.parent.parent.name != ".claude":
        return False
    expanded = os.path.expanduser(os.path.expandvars(path))
    target = Path(os.path.normpath(cwd / expanded))
    return target.is_relative_to(root.parents[2]) and not target.is_relative_to(root)


def team_role(payload: dict[str, Any]) -> str | None:
    """The team role behind this call, or None (main session, another agent).

    ``agent_type`` is set inside a subagent and in a session started with
    ``--agent``; a plugin's agent carries the plugin's name (``dev-team:tester``).
    """
    agent = payload.get("agent_type")
    role = agent.removeprefix(PLUGIN_PREFIX) if isinstance(agent, str) else None
    return role if role in TEAM_ROLES else None


def emit_pretooluse(verdict: Verdict, tag: str) -> None:
    """Print a PreToolUse permission decision (deny / ask) with its reason."""
    json.dump(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": verdict.decision,
                "permissionDecisionReason": f"[{tag}] {verdict.reason}",
            }
        },
        sys.stdout,
    )


# ── Shell parsing ────────────────────────────────────────────────────────────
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


FD_DUP = re.compile(r"(?<![\w&>])([0-9]*>)&([0-9]+|-)(?![\w])")


def quote_fd_dups(text: str) -> str:
    """Quote `2>&1` and `>&2` outside quotes, so the lexer keeps them one word.

    Unquoted, `&` is a control operator: `2>&1` would split into `2>`, `&`, `1`,
    and `1` would be checked as a program.
    """
    out: list[str] = []
    quote: str | None = None
    start = 0
    for i, char in enumerate(text):
        if quote is None and char in "'\"":
            out.append(FD_DUP.sub(r"\1'&\2'", text[start:i]))
            quote, start = char, i
        elif quote is not None and char == quote and not (quote == '"' and text[i - 1] == "\\"):
            out.append(text[start:i + 1])
            quote, start = None, i + 1
    out.append(text[start:] if quote is not None else FD_DUP.sub(r"\1'&\2'", text[start:]))
    return "".join(out)


def tokenize(command: str) -> list[str]:
    """Split a shell command into words and control operators.

    Raises:
        UnparseableCommand: On unbalanced quotes and similar errors.
    """
    text = quote_fd_dups(strip_heredocs(command).replace("`", " ; ").replace("$(", " ( "))
    lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|()\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        return list(lexer)
    except ValueError as exc:
        raise UnparseableCommand(str(exc)) from exc


def segments(tokens: Iterable[str]) -> Iterator[list[str]]:
    """Yield simple commands, split on control operators."""
    current: list[str] = []
    for tok in tokens:
        if tok and (tok in SEPARATORS or set(tok) <= set(";&|()\n")):  # "" is an argument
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
    """Skip shell keywords, env assignments and wrapper commands to reach the real program."""
    i = 0
    while i < len(words):
        word = words[i]
        if ASSIGNMENT.match(word) or word in KEYWORDS:
            i += 1
        elif program(word) in COMMAND_PREFIXES:
            i += 1
            while i < len(words) and words[i].startswith("-"):
                i += 1  # wrapper flags, e.g. `sudo -E`, `xargs -0`
        else:
            break
    return words[i:]


def simple_commands(command: str, depth: int = 0) -> Iterator[list[str]]:
    """Yield every simple command (program first), recursing into `bash -c '…'`.

    Raises:
        UnparseableCommand: If any level cannot be tokenized.
    """
    for seg in segments(tokenize(command)):
        words = strip_prefixes(seg)
        if not words:
            continue
        args = words[1:]
        if program(words[0]) in SHELLS and "-c" in args and depth < 3:
            idx = args.index("-c")
            if idx + 1 < len(args):
                yield from simple_commands(args[idx + 1], depth + 1)
                continue
        yield words


def split_redirects(args: list[str]) -> tuple[list[str], list[str]]:
    """Separate output-redirection targets from ordinary arguments.

    Returns:
        (arguments without redirections, redirection target paths)
    """
    plain: list[str] = []
    targets: list[str] = []
    i = 0
    while i < len(args):
        match = REDIRECT.match(args[i])
        if match and args[i] not in ("-", "--"):
            target = match.group(1)
            if not target and i + 1 < len(args):
                i += 1
                target = args[i]
            if target and not target.startswith("&"):  # 2>&1 is not a file
                targets.append(target)
        else:
            plain.append(args[i])
        i += 1
    return plain, targets


# ── Paths and globs ──────────────────────────────────────────────────────────
def glob_to_regex(pattern: str) -> re.Pattern[str]:
    """Translate a gitignore-style glob (`**`, `*`, `?`) to an anchored regex."""
    out = ""
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif pattern[i] == "*":
            out += "[^/]*"
            i += 1
        elif pattern[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(pattern[i])
            i += 1
    return re.compile(f"^{out}$")


def static_prefix(pattern: str) -> str:
    """The directory part of a glob before its first wildcard (`tests/golden/**` → `tests/golden`)."""
    parts = []
    for part in PurePosixPath(pattern).parts:
        if any(c in part for c in "*?["):
            break
        parts.append(part)
    return "/".join(parts)


def relative_to_project(path: str, root: Path, cwd: Path) -> str | None:
    """Return `path` as a POSIX path relative to `root`, or None if outside it.

    A file in an agent's worktree gets the path it has in the project: the hooks'
    project directory stays the main checkout while the agent works in its copy.
    """
    expanded = os.path.expanduser(os.path.expandvars(path))
    candidate = Path(expanded) if os.path.isabs(expanded) else cwd / expanded
    try:
        rel = Path(os.path.normpath(candidate)).relative_to(root)
    except ValueError:
        return None
    return AGENT_WORKTREE.sub("", rel.as_posix())
