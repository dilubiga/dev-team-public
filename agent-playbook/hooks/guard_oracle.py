"""PreToolUse (Bash) guard: oracles and agent/CI/editor configuration are read-only, for everyone.

Registered in .claude/settings.json (not per agent), so it also covers the
main session. Oracle paths are the globs in `.claude/oracles.txt` (one per
line, `#` comments; default `tests/golden/**`). Edit/Write on them is denied
by permission rules; this hook covers the Bash side:

    sed -i, perl -i, mv, rm, unlink, shred, truncate, cp/install/ln/rsync (destination),
    tee, touch, dd of=, output redirection (> >> 2>),
    git checkout/restore/rm/mv/clean on matching paths.

Removing or overwriting a parent directory (`rm -rf tests`) counts too.
Blocks with exit 2 and the reason on stderr. Writes made from inside a
program (e.g. `python -c "open(...,'w')"`) are out of reach: the golden
manifest check in /verify catches those after the fact.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from _hooklib import (
    UnparseableCommand,
    glob_to_regex,
    in_plugin,
    program,
    project_dir,
    read_payload,
    relative_to_project,
    simple_commands,
    split_redirects,
    static_prefix,
)

DEFAULT_GLOBS = ("tests/golden/**",)
# Agent and editor configuration: where a supply-chain worm (Shai-Hulud and
# variants) persists so that it re-runs when the project is opened (hooks,
# MCP servers, agent prompts, VS Code tasks) or in CI (workflows). Always
# protected, whatever .claude/oracles.txt says, and not configurable from the
# project, so an agent cannot unprotect them by editing a file. Mirrored by
# deny Edit/Write rules in settings.json.template.
AGENT_CONFIG_GLOBS = (
    ".claude/settings.json",
    ".claude/settings.local.json",
    ".claude/hooks/**",
    ".claude/agents/**",
    ".claude/skills/**",
    ".claude/commands/**",
    ".claude/rules/**",
    ".claude/env.sh",
    ".claude/lib/**",
    ".claude/scripts/**",
    ".claude/oracles.txt",
    ".claude/write-scopes.json",
    ".claude/evidence/**",
    ".claude/breaker/**",
    ".github/CODEOWNERS",
    ".mcp.json",
    "CLAUDE.md",
    ".github/workflows/**",
    ".github/copilot-instructions.md",
    ".github/instructions/**",
    ".vscode/tasks.json",
    ".vscode/settings.json",
    ".vscode/launch.json",
    ".npmrc",
    ".worktreeinclude",
)
ALL_ARGS_WRITE = frozenset({"mv", "rm", "unlink", "shred", "truncate", "tee", "touch", "rmdir"})
DEST_WRITE = frozenset({"cp", "install", "ln", "rsync", "scp"})
GIT_PATH_WRITES = frozenset({"checkout", "restore", "rm", "mv", "clean", "stash"})


def load_globs(root: Path) -> list[str]:
    """Read oracle globs from .claude/oracles.txt (defaults if absent)."""
    path = root / ".claude" / "oracles.txt"
    if not path.is_file():
        return list(DEFAULT_GLOBS)
    globs = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
    return [g for g in globs if g and not g.startswith("#")] or list(DEFAULT_GLOBS)


def _is_in_place_flag(prog: str, arg: str) -> bool:
    """True for sed ``-i``/``--in-place`` and perl clusters such as ``-pi`` or ``-i.bak``."""
    if arg.startswith(("--in-place", "-i")):
        return True
    if prog == "sed":  # bundled: -Ei, -ni.bak
        return re.match(r"-[nErsuz]+i", arg) is not None
    # perl bundles switches: -pi, -0pi, -lpi.bak ... (the -e script is a separate word)
    return prog == "perl" and arg.startswith("-") and not arg.startswith("--") and "i" in arg[1:].split(".")[0]


def without_script(prog: str, args: list[str]) -> list[str]:
    """Files named on a `sed` or `perl` command line: its arguments minus the options and the script."""
    takes_script = r"-[nErsuz]*[ef]|--expression|--file" if prog == "sed" else r"-[A-Za-z0-9]*[eE]"
    files: list[str] = []
    given = skip = False
    for arg in args:
        if skip:
            skip = False
        elif re.fullmatch(takes_script, arg):
            given = skip = True
        elif prog == "sed" and re.match(r"--expression=|--file=|-[nErsuz]*[ef].", arg):
            given = True
        elif arg and not arg.startswith("-"):
            files.append(arg)
    return files if given or prog == "perl" else files[1:]


def write_targets(words: list[str]) -> list[str]:
    """Paths a simple command may modify, move or delete."""
    prog = program(words[0])
    args, targets = split_redirects(words[1:])
    plain = [a for a in args if not a.startswith("-")]

    if prog in ("sed", "perl"):
        if any(_is_in_place_flag(prog, a) for a in args):
            targets += without_script(prog, args)
    elif prog in ALL_ARGS_WRITE:
        targets += plain
    elif prog in DEST_WRITE and plain:
        targets.append(plain[-1])
    elif prog == "dd":
        targets += [a[3:] for a in args if a.startswith("of=")]
    elif prog == "git":
        sub_idx = next((i for i, a in enumerate(args) if not a.startswith("-")), None)
        if sub_idx is not None and args[sub_idx] in GIT_PATH_WRITES:
            rest = args[sub_idx + 1 :]
            paths = rest[rest.index("--") + 1 :] if "--" in rest else [a for a in rest if not a.startswith("-")]
            targets += paths or ["."]  # bare `git stash` / `git clean -f` touch the whole tree
    return targets


def protects(rel: str, globs: list[str]) -> str | None:
    """Return the glob that `rel` (or a directory containing oracles) hits, if any."""
    for glob in globs:
        prefix = static_prefix(glob)
        if glob_to_regex(glob).match(rel):
            return glob
        if rel == "." or prefix == rel or prefix.startswith(rel.rstrip("/") + "/"):
            return glob
    return None


def check_command(command: str, root: Path, cwd: Path, globs: list[str]) -> str | None:
    """Return a refusal reason, or None if the command leaves oracles alone."""
    try:
        commands = list(simple_commands(command))
    except UnparseableCommand:
        if any(static_prefix(g) and static_prefix(g) in command for g in globs):
            return "the command mentions an oracle path and could not be parsed"
        return None
    for words in commands:
        if program(words[0]) == "cd" and len(words) > 1:
            cwd = (cwd / words[1]).resolve() if not Path(words[1]).is_absolute() else Path(words[1])
            continue
        for target in write_targets(words):
            rel = relative_to_project(target, root, cwd)
            if in_plugin(target, root, cwd):
                return f"`{' '.join(words)}` would modify the dev-team plugin itself"
            if rel is None:
                continue
            glob = protects(rel, globs)
            if glob:
                return f"`{' '.join(words)}` would modify `{rel}`, which is protected by `{glob}`"
    return None


def main() -> int:
    payload = read_payload()
    if payload.get("tool_name") != "Bash":
        return 0
    root = project_dir(payload)
    cwd = Path(payload.get("cwd") or root)
    command = (payload.get("tool_input") or {}).get("command") or ""
    reason = check_command(command, root, cwd, list(AGENT_CONFIG_GLOBS))
    if reason is not None:
        print(
            f"[guard:config] Blocked: {reason}. Agent, CI and editor configuration is changed by a human only: "
            "it is where supply-chain malware hides to re-run on the next session or CI build. Describe the "
            "change you need in your report instead.",
            file=sys.stderr,
        )
        return 2
    reason = check_command(command, root, cwd, load_globs(root))
    if reason is None:
        return 0
    print(
        f"[guard:oracle] Blocked: {reason}. Oracles (.claude/oracles.txt) are the source of truth and "
        "read-only. If a computed value disagrees with one, report both values and stop; only a human "
        "regenerates an oracle.",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
