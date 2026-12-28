"""Deterministic pre-commit check: ruff, mypy, pytest and oracle integrity, one JSON verdict.

Used by the ``/verify`` skill and by ``/execute`` before the commit gate.

    run_py .claude/scripts/verify.py                    # agents and humans; exit 0 = OK, 1 = KO
    run_py .claude/scripts/verify.py --lint             # ruff only
    python .claude/scripts/verify.py --write-manifest   # humans only, after reviewing an oracle change

Checks:
    ruff    errors this change adds: files that differ from the last commit, minus the errors
            they already had. Older errors are counted in the summary, and do not block.
            Outside git, every error counts
    mypy    only when the project configures it (``[tool.mypy]``, ``mypy.ini``, ``setup.cfg``)
    pytest  the whole suite; skipped only when the project has no tests at all
    golden  every file matched by ``.claude/oracles.txt`` has the hash recorded in
            ``tests/golden/MANIFEST.sha256`` and no uncommitted change

A skipped check is always reported, never counted as passed in silence. Hashes
ignore CRLF/LF differences, so a Windows checkout gives the same result.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

LOG = logging.getLogger("verify")
MANIFEST = Path("tests/golden/MANIFEST.sha256")
DEFAULT_ORACLES = ("tests/golden/**",)
TAIL_LINES = 25
Status = Literal["ok", "ko", "skipped"]


@dataclass(frozen=True)
class Check:
    """Outcome of one check. ``detail`` holds the end of the output, or the reason."""

    name: str
    status: Status
    summary: str
    detail: str = ""


def project_python(root: Path) -> str:
    """The project's virtualenv if there is one, else the current interpreter."""
    for candidate in (root / ".venv" / "bin" / "python", root / ".venv" / "Scripts" / "python.exe"):
        if candidate.is_file():
            return str(candidate)
    return sys.executable


def run_tool(root: Path, name: str, args: list[str], timeout: int) -> tuple[int | None, str]:
    """Run ``python -m <tool>``. Returns (exit code, output); None = could not finish."""
    cmd = [project_python(root), "-m", name, *args]
    try:
        proc = subprocess.run(cmd, cwd=root, capture_output=True, encoding="utf-8", errors="replace",
                              timeout=timeout, check=False, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return None, f"{name} did not finish in {timeout}s"
    output = (proc.stdout + proc.stderr).strip()
    if f"No module named {name}" in output:
        return None, f"{name} is not installed for {cmd[0]}"
    return proc.returncode, "\n".join(output.splitlines()[-TAIL_LINES:])


def last_line(text: str) -> str:
    lines = [line for line in text.splitlines() if line.strip()]
    return lines[-1].strip(" =") if lines else ""


def tool_check(root: Path, name: str, args: list[str], timeout: int) -> Check:
    code, output = run_tool(root, name, args, timeout)
    if code == 0:
        return Check(name, "ok", last_line(output))
    return Check(name, "ko", output if code is None else f"exit {code}: {last_line(output)}", output)


def ruff(root: Path, args: list[str], timeout: int, source: str | None = None) -> list[dict]:
    """Errors found by ruff, as its JSON objects.

    Raises:
        RuntimeError: If ruff could not do its work.
    """
    cmd = [project_python(root), "-m", "ruff", "check", "--output-format", "json", *args]
    try:
        proc = subprocess.run(cmd, cwd=root, input=source or "", capture_output=True, encoding="utf-8", errors="replace",
                              timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"ruff did not finish in {timeout}s") from exc
    if "No module named ruff" in proc.stderr:
        raise RuntimeError(f"ruff is not installed for {cmd[0]}")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"exit {proc.returncode}: {last_line(proc.stderr)}") from exc


def changed_files(root: Path) -> set[str] | None:
    """Files that differ from the last commit, new ones included; None without a commit to compare with."""
    names = ""
    for args in (["diff", "--name-only", "-z", "--relative", "HEAD"], ["ls-files", "-z", "--others", "--exclude-standard"]):
        proc = subprocess.run(["git", *args], cwd=root, capture_output=True, encoding="utf-8", errors="surrogateescape",
                              check=False)
        if proc.returncode:
            return None
        names += proc.stdout
    return {n for n in names.split("\0") if n}


def check_ruff(root: Path, timeout: int) -> Check:
    """Only the errors that the current change adds are blocking."""
    def key(error: dict) -> tuple[str, str]:
        return str(error["code"]), error["message"]  # not the line: old errors move

    try:
        by_file: dict[str, list[dict]] = {}
        for error in ruff(root, [".", "--extend-exclude", ".claude"], timeout):
            by_file.setdefault(Path(error["filename"]).resolve().relative_to(root).as_posix(), []).append(error)
        changed = changed_files(root)
        new: list[str] = []
        older = 0
        for name, errors in sorted(by_file.items()):
            before: Counter[tuple[str, str]] = Counter()
            if changed is not None and name not in changed:
                older += len(errors)
                continue
            if changed is not None:
                # An approved acceptance test gets its final name just before the commit (acceptance.py finish).
                for old in (name, name.replace("tests/acceptance/test_issue_", "tests/acceptance/issue_")):
                    proc = subprocess.run(["git", "show", f"HEAD:./{old}"], cwd=root, capture_output=True, encoding="utf-8",
                                          errors="replace", check=False)
                    if proc.returncode == 0:
                        before = Counter(map(key, ruff(root, ["--stdin-filename", name, "-"], timeout, proc.stdout)))
                        break
            for error in errors:
                if before[key(error)] > 0:
                    before[key(error)] -= 1
                    older += 1
                else:
                    new.append(f"{name}:{error['location']['row']}: {error['code'] or 'syntax'} {error['message']}")
    except RuntimeError as exc:
        return Check("ruff", "ko", str(exc))
    aside = f"; {older} older error(s), not blocking" if older else ""
    if new:
        return Check("ruff", "ko", f"{len(new)} new error(s): {'; '.join(new[:5])}{aside}", "\n".join(new[:TAIL_LINES]))
    return Check("ruff", "ok", f"no new error{aside}")


def check_mypy(root: Path, timeout: int) -> Check:
    """Type check, with the project's own configuration."""
    configs = {"pyproject.toml": "[tool.mypy]", "setup.cfg": "[mypy]", "mypy.ini": "[mypy]", ".mypy.ini": "[mypy]"}
    configured = any((root / f).is_file() and section in (root / f).read_text(encoding="utf-8", errors="replace")
                     for f, section in configs.items())
    if not configured:
        return Check("mypy", "skipped", "no mypy configuration in this project")
    has_targets = any(re.search(r"^\s*(files|packages|modules)\s*=", (root / f).read_text(encoding="utf-8"), re.MULTILINE)
                      for f in configs if (root / f).is_file())
    return tool_check(root, "mypy", [] if has_targets else ["."], timeout)


def check_pytest(root: Path, timeout: int) -> Check:
    """Full suite. Failing test names go into the summary."""
    ignored = {".venv", "venv", "node_modules", ".git", ".claude"}
    has_tests = any(not ignored & set(p.relative_to(root).parts)
                    for pattern in ("test_*.py", "*_test.py") for p in root.rglob(pattern))
    if not has_tests:
        return Check("pytest", "skipped", "the project has no test file")
    code, output = run_tool(root, "pytest", ["-q", "-p", "no:cacheprovider"], timeout)
    if code == 0:
        return Check("pytest", "ok", last_line(output))
    if code is None:
        return Check("pytest", "ko", output)
    failed = re.findall(r"^(?:FAILED|ERROR) (\S+)", output, re.MULTILINE)
    what = f"failing: {', '.join(failed[:5])}" if failed else last_line(output)
    return Check("pytest", "ko", f"exit {code}: {what}", output)


# ── Oracles ──────────────────────────────────────────────────────────────────
def oracle_globs(root: Path) -> tuple[str, ...]:
    config = root / ".claude" / "oracles.txt"
    if not config.is_file():
        return DEFAULT_ORACLES
    lines = (line.strip() for line in config.read_text(encoding="utf-8").splitlines())
    return tuple(line for line in lines if line and not line.startswith("#"))


def oracle_files(root: Path) -> dict[str, str]:
    """{relative posix path: sha256} of every oracle file, the manifest excluded."""
    found: dict[str, str] = {}
    for glob in oracle_globs(root):
        # Path.glob("x/**") lists only folders before Python 3.13.
        for path in root.glob(f"{glob}/*" if glob.endswith("**") else glob):
            rel = path.relative_to(root)
            if path.is_file() and rel != MANIFEST:
                found[rel.as_posix()] = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    return dict(sorted(found.items()))


def uncommitted(root: Path, paths: list[str]) -> list[str]:
    """Oracle paths (manifest included) that differ from HEAD; empty outside git."""
    proc = subprocess.run(["git", "-c", "core.quotepath=off", "status", "--porcelain", "--untracked-files=all", "--",
                           *paths], cwd=root, capture_output=True, encoding="utf-8", check=False)
    return [line[3:] for line in proc.stdout.splitlines()] if proc.returncode == 0 else []


def check_golden(root: Path) -> Check:
    """Oracle files match the manifest and HEAD."""
    actual = oracle_files(root)
    manifest = root / MANIFEST
    if not actual and not manifest.is_file():
        return Check("golden", "skipped", "no oracle file in this project")
    if not manifest.is_file():
        return Check("golden", "ko", f"{len(actual)} oracle file(s) but no {MANIFEST.as_posix()}: a human reviews them "
                     "and runs verify.py --write-manifest")
    expected = {}
    for line in manifest.read_text(encoding="utf-8").splitlines():
        digest, _, name = line.partition("  ")
        if name:
            expected[name] = digest
    problems = [f"modified: {n}" for n in expected if n in actual and actual[n] != expected[n]]
    problems += [f"missing: {n}" for n in expected if n not in actual]
    problems += [f"not in the manifest: {n}" for n in actual if n not in expected]
    problems += [f"uncommitted change: {n}" for n in uncommitted(root, [*oracle_globs(root), MANIFEST.as_posix()])]
    if problems:
        return Check("golden", "ko", "; ".join(problems[:8]),
                     "Oracles are read-only for agents. A human reviews the change, restores or accepts it.")
    return Check("golden", "ok", f"{len(actual)} oracle file(s) match the manifest")


def write_manifest(root: Path) -> int:
    """Record the current hashes. Refused inside a Claude Code session."""
    if os.environ.get("CLAUDECODE"):
        LOG.error("Refused: agents never accept an oracle change. A human runs this in their own terminal.")
        return 2
    files = oracle_files(root)
    if not files:
        LOG.error("No oracle file matches .claude/oracles.txt; nothing to record.")
        return 2
    (root / MANIFEST).parent.mkdir(parents=True, exist_ok=True)
    (root / MANIFEST).write_text("".join(f"{h}  {n}\n" for n, h in files.items()), encoding="utf-8", newline="\n")
    LOG.info("%s: %d file(s). Review it with git diff, then commit.", MANIFEST.as_posix(), len(files))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--timeout", type=int, default=600, help="seconds per tool")
    parser.add_argument("--lint", action="store_true", help="ruff only")
    parser.add_argument("--write-manifest", action="store_true", help="humans only: accept the current oracles")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    root = args.root.resolve()
    if args.write_manifest:
        return write_manifest(root)
    checks = [check_ruff(root, args.timeout)]
    if not args.lint:
        checks += [check_mypy(root, args.timeout), check_pytest(root, args.timeout), check_golden(root)]
    failed = [c for c in checks if c.status == "ko"]
    report = {"verdict": "KO" if failed else "OK", "reasons": [f"{c.name}: {c.summary}" for c in failed],
              "skipped": [f"{c.name}: {c.summary}" for c in checks if c.status == "skipped"],
              "checks": [asdict(c) for c in checks]}
    sys.stdout.write(json.dumps(report, indent=2, ensure_ascii=True) + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
