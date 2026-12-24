"""Bring a software-engineer worktree's changes back into the main checkout.

The SWE runs with ``isolation: worktree`` and never commits, so its work is an
uncommitted diff inside a temporary worktree. The rest of the pipeline (tester,
QA reviewer, PM, technical writer, human diff review before commit) works on
the main checkout. This script is the bridge, called by ``/execute``:

    collect --issue N --worktree PATH
        Diff the worktree against its HEAD (tracked + new files), replace the
        previous handoff for issue N in the main checkout with this one, save
        the patch to .claude/handoff/issue-N.patch and remove the worktree.
        If PATH is the main checkout itself (isolation did not apply, e.g.
        ``claude --agent``), it does nothing.
    path --issue N
        Print the absolute path of issue N's saved patch (empty if none). The
        orchestrator gives it to a rework SWE, which applies it first: its new
        worktree starts from HEAD and would not contain the earlier attempt.
    review --issue N
        Write the main checkout's uncommitted diff (new files included) to
        .claude/review/issue-N.diff for the read-only qa-reviewer.
    clean --issue N
        Delete issue N's saved patch and review diff (after the commit in /execute step 2g).

Requires ``worktree.baseRef: "head"`` in settings.json: the worktree must start
at the main checkout's HEAD, otherwise ``collect`` refuses (exit 3).

New files are staged one by one, never with ``git add -A``: inside the Bash
sandbox, protected paths (.bashrc, .npmrc, .mcp.json, ...) show up as untracked
device nodes for the duration of the command, and git refuses to add them.

Exit codes: 0 ok, 1 git failure, 2 usage error, 3 base mismatch.
"""

from __future__ import annotations

import argparse
import json
import logging
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

LOG = logging.getLogger("worktree_handoff")
HANDOFF_DIR = Path(".claude") / "handoff"
REVIEW_DIR = Path(".claude") / "review"


class HandoffError(RuntimeError):
    """A git step failed or the worktree is not usable; carries the exit code."""

    def __init__(self, message: str, code: int = 1) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Handoff:
    """Result of ``collect``."""

    issue: int
    patch: Path | None
    files: tuple[str, ...]
    worktree_removed: bool
    skipped_reason: str = ""


def git(repo: Path, *args: str, stdin: bytes | None = None) -> bytes:
    """Run git in ``repo`` and return stdout; raise HandoffError on failure."""
    proc = subprocess.run(["git", "-C", str(repo), *args], input=stdin, capture_output=True, check=False)
    if proc.returncode != 0:
        raise HandoffError(f"git {' '.join(args)} failed in {repo}: {proc.stderr.decode(errors='replace').strip()}")
    return proc.stdout


def toplevel(path: Path) -> Path:
    return Path(git(path, "rev-parse", "--show-toplevel").decode().strip()).resolve()


def common_dir(path: Path) -> Path:
    return Path(git(path, "rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip()).resolve()


def patch_path(main: Path, issue: int) -> Path:
    return main / HANDOFF_DIR / f"issue-{issue}.patch"


def review_path(main: Path, issue: int) -> Path:
    return main / REVIEW_DIR / f"issue-{issue}.diff"


def new_files(repo: Path) -> list[str]:
    """Untracked, non-ignored regular files and symlinks (no sandbox device nodes)."""
    names = git(repo, "ls-files", "-z", "--others", "--exclude-standard").decode().split("\0")
    return [n for n in names if n and ((repo / n).is_file() or (repo / n).is_symlink())]


def add_new_files(repo: Path, *options: str) -> None:
    names = new_files(repo)
    if names:
        git(repo, "add", *options, "--pathspec-from-file=-", "--pathspec-file-nul",
            stdin="\0".join(f":(literal){n}" for n in names).encode())


def review(main: Path, issue: int) -> Path:
    """Save the uncommitted diff for the reviewer. Nothing is staged (`add -N` only)."""
    main = toplevel(main)
    ensure_ignored_dir(main, REVIEW_DIR)
    add_new_files(main, "-N")
    target = review_path(main, issue)
    target.write_bytes(git(main, "diff", "HEAD"))
    return target


def ensure_ignored_dir(main: Path, relative: Path) -> Path:
    """Create a scratch folder with a .gitignore so its content is never committed."""
    directory = main / relative
    directory.mkdir(parents=True, exist_ok=True)
    ignore = directory / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")
    return directory


def collect(main: Path, worktree: Path, issue: int, keep_worktree: bool = False) -> Handoff:
    """Move the worktree's uncommitted diff into the main checkout (see module doc)."""
    main = toplevel(main)
    worktree = toplevel(worktree)
    if worktree == main:
        return Handoff(issue, None, (), False, "worktree is the main checkout (isolation did not apply)")
    if common_dir(worktree) != common_dir(main):
        raise HandoffError(f"{worktree} is not a worktree of {main}", code=2)

    main_head = git(main, "rev-parse", "HEAD").decode().strip()
    wt_head = git(worktree, "rev-parse", "HEAD").decode().strip()
    if wt_head != main_head:
        raise HandoffError(
            f"worktree HEAD {wt_head[:12]} differs from main HEAD {main_head[:12]}: set worktree.baseRef to "
            "\"head\" in .claude/settings.json (the default starts worktrees from the default branch), "
            "and the SWE must not commit.",
            code=3,
        )

    git(worktree, "add", "-u")
    add_new_files(worktree)
    patch = git(worktree, "diff", "--cached", "--binary", "HEAD")
    files = tuple(git(worktree, "diff", "--cached", "--name-only", "HEAD").decode().split())

    saved = patch_path(main, issue)
    if saved.exists():  # rework: the new patch already contains the previous attempt
        git(main, "apply", "--check", "-R", str(saved))
        git(main, "apply", "-R", str(saved))
    if patch:
        git(main, "apply", "--check", stdin=patch)
        git(main, "apply", stdin=patch)
        ensure_ignored_dir(main, HANDOFF_DIR)
        saved.write_bytes(patch)
    elif saved.exists():
        saved.unlink()

    removed = False
    if not keep_worktree:
        branch = git(worktree, "branch", "--show-current").decode().strip()
        git(main, "worktree", "remove", "--force", str(worktree))
        removed = True
        if branch:
            try:  # the branch has no commits of its own, so -d succeeds; keep it otherwise
                git(main, "branch", "-d", branch)
            except HandoffError as err:
                LOG.warning("kept branch %s: %s", branch, err)
    return Handoff(issue, saved if patch else None, files, removed)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p_collect = sub.add_parser("collect")
    p_collect.add_argument("--issue", type=int, required=True)
    p_collect.add_argument("--worktree", type=Path, required=True)
    p_collect.add_argument("--keep-worktree", action="store_true")
    for name in ("path", "review", "clean"):
        sub.add_parser(name).add_argument("--issue", type=int, required=True)
    parser.add_argument("--main", type=Path, default=Path.cwd(), help="main checkout (default: cwd)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="worktree_handoff: %(message)s")

    try:
        main_dir = toplevel(args.main)
        if args.command == "path":
            saved = patch_path(main_dir, args.issue)
            print(saved if saved.exists() else "")
            return 0
        if args.command == "clean":
            patch_path(main_dir, args.issue).unlink(missing_ok=True)
            review_path(main_dir, args.issue).unlink(missing_ok=True)
            return 0
        if args.command == "review":
            print(review(main_dir, args.issue))
            return 0
        result = collect(main_dir, args.worktree, args.issue, args.keep_worktree)
    except HandoffError as err:
        LOG.error("%s", err)
        return err.code
    print(json.dumps({"issue": result.issue, "patch": str(result.patch) if result.patch else None,
                      "files": list(result.files), "worktree_removed": result.worktree_removed,
                      "skipped": result.skipped_reason or None}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
