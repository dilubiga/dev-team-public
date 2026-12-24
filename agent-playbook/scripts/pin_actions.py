"""Pin GitHub Actions in workflow files to commit SHAs.

A tag such as ``actions/checkout@v4`` can be moved by whoever controls the
action's repository; a 40-character commit SHA cannot. This rewrites

    uses: actions/checkout@v4
into
    uses: actions/checkout@<sha> # v4

resolving each tag with ``git ls-remote`` (needs network access to github.com).
Already-pinned and local (``./``) actions are left alone. Run it on your own
machine, review the diff, commit.

Usage:
    python agent-playbook/scripts/pin_actions.py [.github/workflows] [--check]
"""

from __future__ import annotations

import argparse
import logging
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

LOG = logging.getLogger("pin_actions")
USES = re.compile(r"^(?P<indent>\s*-?\s*uses:\s*)(?P<repo>[\w.-]+/[\w.-]+)(?P<path>/[\w./-]+)?@(?P<ref>[^\s#]+)"
                  r"(?P<rest>.*)$")
SHA = re.compile(r"^[0-9a-f]{40}$")

Resolver = Callable[[str, str], str]


def ls_remote(repo: str, ref: str) -> str:
    """Return the commit SHA a tag or branch of github.com/<repo> points to (annotated tags peeled)."""
    out = subprocess.run(["git", "ls-remote", f"https://github.com/{repo}", f"refs/tags/{ref}", f"refs/tags/{ref}^{{}}",
                          f"refs/heads/{ref}"], capture_output=True, encoding="utf-8", errors="replace", check=True).stdout
    refs = dict(line.split("\t")[::-1] for line in out.splitlines() if "\t" in line)
    sha = refs.get(f"refs/tags/{ref}^{{}}") or refs.get(f"refs/tags/{ref}") or refs.get(f"refs/heads/{ref}")
    if not sha:
        raise LookupError(f"{repo}@{ref} not found")
    return sha


def pin_text(text: str, resolve: Resolver) -> tuple[str, list[str]]:
    """Rewrite every unpinned `uses:` line; return the new text and the changes made."""
    changes: list[str] = []
    lines = []
    for line in text.splitlines(keepends=True):
        match = USES.match(line.rstrip("\n"))
        if not match or SHA.match(match["ref"]):
            lines.append(line)
            continue
        sha = resolve(match["repo"], match["ref"])
        newline = "\n" if line.endswith("\n") else ""
        lines.append(f"{match['indent']}{match['repo']}{match['path'] or ''}@{sha} # {match['ref']}{newline}")
        changes.append(f"{match['repo']}@{match['ref']} -> {sha[:12]}")
    return "".join(lines), changes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("directory", nargs="?", type=Path, default=Path(".github/workflows"))
    parser.add_argument("--check", action="store_true", help="only report unpinned actions; exit 1 if any")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="pin_actions: %(message)s")

    unpinned = 0
    for path in sorted(args.directory.glob("*.y*ml")):
        text = path.read_text(encoding="utf-8")
        if args.check:
            refs = [m["ref"] for m in map(USES.match, text.splitlines()) if m and not SHA.match(m["ref"])]
            unpinned += len(refs)
            for ref in refs:
                LOG.info("%s: unpinned @%s", path, ref)
            continue
        new, changes = pin_text(text, ls_remote)
        if changes:
            path.write_text(new, encoding="utf-8")
            for change in changes:
                LOG.info("%s: %s", path, change)
    return 1 if unpinned else 0


if __name__ == "__main__":
    sys.exit(main())
