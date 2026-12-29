#!/usr/bin/env python3
"""Line coverage of lib/tracker/*.sh, measured with bash's own trace (no tool to install).

    python lib/tracker/tests/coverage.py [--min 80] [--missing]

Every bash started by the tests reads $BASH_ENV, which turns on `set -x` with the file and line in
the prompt. A line counts when a command starts on it; comments, closing words (fi, done, esac),
function headers and the inside of a quoted awk or jq program do not.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

TESTS = Path(__file__).resolve().parent
TRACE = r"""exec {BASH_XTRACEFD}>>"${TRACKER_TRACE}/$$"
PS4='+@${BASH_SOURCE[0]}:${LINENO}@ '
set -x
"""
NOT_A_COMMAND = re.compile(r"(#.*|[{}()]+|fi|done|esac|else|then|do|;;|\w+\(\) \{|[\w|*.\"/-]+\)|\*\)|function .*)\s*(#.*)?")


def commands(path: Path) -> set[int]:
    """Lines on which a command starts."""
    found: set[int] = set()
    quote, continued, array = "", False, False
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        text = line.strip()
        if not quote and not continued and not array and text and not NOT_A_COMMAND.fullmatch(text):
            found.add(number)
        if not quote and text.startswith("#"):
            continue
        if not quote and re.search(r"=\($", text):
            array = True
        elif array and text == ")":
            array = False
        escaped = False
        for position, char in enumerate(line):
            if escaped:
                escaped = False
            elif char == "\\" and quote != "'":
                escaped = True
            elif quote:
                quote = "" if char == quote else quote
            elif char in "'\"":
                quote = char
            elif char == "#" and (position == 0 or line[position - 1].isspace()):
                break
        continued = escaped or (not quote and text.endswith(("|", "&&", "||")))
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--min", type=float, default=0, help="fail under this percentage, for each file")
    parser.add_argument("--missing", action="store_true", help="list the lines no test runs")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        trace = Path(folder) / "trace"
        trace.mkdir()
        start = Path(folder) / "start.sh"
        start.write_text(TRACE, encoding="utf-8", newline="\n")
        env = {**os.environ, "BASH_ENV": str(start), "TRACKER_TRACE": str(trace)}
        runs = [subprocess.Popen(command, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for command in (
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(TESTS)],
            ["bats", *map(str, sorted(TESTS.glob("*.bats")))])]
        if any([run.wait() for run in runs]):  # a list: wait for both, even when the first fails
            print("coverage: the tests fail; run `make test-tracker` first", file=sys.stderr)
            return 2
        ran: dict[str, set[int]] = {}
        for log in trace.iterdir():
            for match in re.finditer(r"\+@([^\n@]*):(\d+)@ ", log.read_text(encoding="utf-8", errors="replace")):
                ran.setdefault(os.path.basename(match[1]), set()).add(int(match[2]))
    low = False
    for path in sorted(TESTS.parent.glob("*.sh")):
        lines = commands(path)
        hit = lines & ran.get(path.name, set())
        share = 100 * len(hit) / len(lines)
        low |= share < args.min
        print(f"{path.name:20} {len(hit):4}/{len(lines):<4} {share:5.1f} %")
        if args.missing:
            print("    not run:", " ".join(map(str, sorted(lines - hit))) or "none")
    return 1 if low else 0


if __name__ == "__main__":
    raise SystemExit(main())
