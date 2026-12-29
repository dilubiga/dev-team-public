"""One git worktree per task, so that several tasks can be in progress at once.

    dev_team task_worktrees.py open --issue 7
        Create .claude/worktrees/issue-7 on the branch task/issue-7, from the current
        commit, or find it again. Prints its path.
    dev_team task_worktrees.py run --issue 7 verify.py [arguments]
        Run a team script there: acceptance.py or verify.py.
    dev_team task_worktrees.py review --issue 7
        Write the task's diff for the qa-reviewer, in its worktree.
    dev_team task_worktrees.py commit --issue 7 -m "[ISSUE-7] message" FILE...
        Commit these files, and nothing else, on the task's branch.
    dev_team task_worktrees.py integrate --issue 7
        Once the task is committed on its branch: bring in what the other tasks added to
        the main checkout, run verify.py on the result, then move the main checkout to it
        and remove the worktree. Nothing moves if one of these steps fails.
    dev_team task_worktrees.py list

`open`, `review`, `commit` and `integrate` write in .git/worktrees, which Claude Code's
sandbox keeps read-only: settings.json lets these four out of it. `run`, which executes
the project's code, stays inside.

Agents are started there by ``run_headless.py --task-worktree``. Tracker files, the
breaker, the budget and the logs stay in the main checkout.

A new worktree has only committed files, plus the ignored ones that .worktreeinclude
names. A package installed in development mode (`pip install -e`) still points to the
main checkout: tests must find the code by path (pytest's `pythonpath`).

Exit codes: 0 ok, 1 git failure, 2 usage, 3 not ready (uncommitted work, an agent still
at work), 4 merge conflict, 5 verify.py says KO on the merged code. `run` gives the script's own.
"""

from __future__ import annotations

import argparse
import logging
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from batch import Held, checkout_lock, folder, lock_any
from worktree_handoff import HandoffError, git, new_files, patch_path, review, toplevel

LOG = logging.getLogger("task_worktrees")
WORKTREES = Path(".claude") / "worktrees"
RUNNABLE = ("acceptance.py", "verify.py")
MODEL_LOG = Path(".claude") / "model-log.jsonl"
NOT_WORK = ("tracker/", "logs/", ".claude/")  # changes there are not a task's work


def worktree(main: Path, issue: int) -> Path:
    return main / WORKTREES / f"issue-{issue}"


def existing(main: Path, issue: int) -> Path:
    path = worktree(main, issue)
    if not (path / ".git").is_file():
        raise HandoffError(f"no worktree for issue {issue}: run `task_worktrees.py open --issue {issue}` first", code=2)
    return path


def text(repo: Path, *args: str) -> str:
    return git(repo, *args).decode(errors="replace").strip()


def unfinished(repo: Path) -> list[str]:
    """Uncommitted files that are somebody's work."""
    changed = git(repo, "diff", "--name-only", "-z", "HEAD").decode().split("\0") + new_files(repo)
    return sorted({n for n in changed if n and not n.startswith(NOT_WORK)})


def copy_included(main: Path, target: Path) -> None:
    """Ignored files named by .worktreeinclude, as Claude Code does for its own worktrees."""
    if not (main / ".worktreeinclude").is_file():
        return
    listed = ["ls-files", "-z", "--others", "--ignored"]
    named = set(git(main, *listed, "--exclude-from=.worktreeinclude").decode().split("\0"))
    ignored = set(git(main, *listed, "--exclude-standard").decode().split("\0"))
    for name in sorted((named & ignored) - {""}):
        if name.startswith(WORKTREES.as_posix()) or not (main / name).is_file() or (target / name).exists():
            continue
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(main / name, target / name)


def open_task(main: Path, issue: int) -> Path:
    """Create the task's worktree, or return the one it has."""
    path, branch = worktree(main, issue), f"task/issue-{issue}"
    if (path / ".git").is_file():
        return path
    for needed in ("CLAUDE.md", ".claude/settings.json"):
        if not git(main, "ls-files", "--", needed).strip():
            raise HandoffError(f"{needed} is not committed: agents in a worktree would work without it", code=3)
    work = unfinished(main)
    if work or patch_path(main, issue).exists():
        raise HandoffError("the main checkout has work in progress, which a worktree would not contain: finish and commit it "
                           f"first ({', '.join(work[:5]) or patch_path(main, issue).name})", code=3)
    known = text(main, "branch", "--list", "--format=%(refname:short)", branch)
    git(main, "worktree", "add", *([str(path), branch] if known else ["-b", branch, str(path), "HEAD"]))
    copy_included(main, path)
    return path


def run_there(main: Path, issue: int, script: str, arguments: Sequence[str]) -> int:
    if script not in RUNNABLE:
        raise HandoffError(f"only {', '.join(RUNNABLE)} run in a task's worktree", code=2)
    cmd = [sys.executable, str(Path(__file__).with_name(script)), *arguments]
    return subprocess.run(cmd, cwd=existing(main, issue), check=False).returncode


def commit(main: Path, issue: int, message: str, files: Sequence[str]) -> str:
    path = existing(main, issue)
    named = [f":(literal){name}" for name in files]
    git(path, "add", "-A", "--", *named)
    git(path, "commit", "-q", "-m", message, "--", *named)
    return text(path, "rev-parse", "--short", "HEAD")


def integrate(main: Path, issue: int) -> str:
    """Move the main checkout to the task's commits, checked together with the other tasks' ones."""
    path = existing(main, issue)
    try:
        with (lock_any([checkout_lock(main, path)], 0, "an agent still works on this task"),
              lock_any([folder(main) / "integrate.lock"], 600, "another task is being integrated")):
            return _integrate(main, path, issue)
    except Held as exc:
        raise HandoffError(str(exc), code=3) from exc


def _integrate(main: Path, path: Path, issue: int) -> str:
    work = unfinished(path)
    if work:
        raise HandoffError(f"commit the task on its branch first: {', '.join(work[:5])}", code=3)
    base, branch = text(main, "rev-parse", "HEAD"), text(path, "branch", "--show-current")
    if not text(path, "rev-list", f"{base}..HEAD"):
        raise HandoffError(f"{branch} has no commit to integrate", code=3)
    if text(path, "merge-base", "HEAD", base) != base:
        try:
            git(path, "merge", "--no-edit", base)
        except HandoffError as err:
            files = text(path, "diff", "--name-only", "--diff-filter=U").splitlines()
            if not files:
                raise
            git(path, "merge", "--abort")
            raise HandoffError(f"another task changed the same lines ({', '.join(files)}): a human merges {base[:12]} "
                               f"into {branch}. Nothing was changed", code=4) from err
    if run_there(main, issue, "verify.py", []) != 0:
        raise HandoffError(f"verify.py says KO on {branch} with the other tasks' changes. The main checkout did not move", code=5)
    git(main, "merge", "--ff-only", branch)
    if (path / MODEL_LOG).is_file():
        with (main / MODEL_LOG).open("ab") as log:
            log.write((path / MODEL_LOG).read_bytes())
    git(main, "worktree", "remove", str(path))
    git(main, "branch", "-d", branch)
    return text(main, "rev-parse", "--short", "HEAD")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    for name in ("open", "integrate", "run", "review", "commit"):
        sub.add_parser(name).add_argument("--issue", type=int, required=True)
    there = sub.choices["run"]
    there.add_argument("script")
    there.add_argument("arguments", nargs=argparse.REMAINDER)
    sub.choices["commit"].add_argument("-m", "--message", required=True)
    sub.choices["commit"].add_argument("files", nargs="+")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="task_worktrees: %(message)s")
    try:
        root = toplevel(Path.cwd())
        if root.parent.name == "worktrees" and root.parent.parent.name == ".claude":
            raise HandoffError("run this from the main checkout", code=2)
        if args.command == "open":
            print(open_task(root, args.issue))
        elif args.command == "run":
            return run_there(root, args.issue, args.script, args.arguments)
        elif args.command == "review":
            print(review(existing(root, args.issue), args.issue))
        elif args.command == "commit":
            print(f"committed at {commit(root, args.issue, args.message, args.files)}")
        elif args.command == "integrate":
            print(f"issue {args.issue} is in the main checkout, at {integrate(root, args.issue)}")
        else:
            for path in sorted((root / WORKTREES).glob("issue-*")):
                print(f"{path.name}\t{len(unfinished(path))} uncommitted file(s)\t{path}")
    except HandoffError as err:
        LOG.error("%s", err)
        return err.code
    return 0


if __name__ == "__main__":
    sys.exit(main())
