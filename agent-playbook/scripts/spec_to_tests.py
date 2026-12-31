"""Write pytest tests from a groomed specification alone, with a sandboxed `claude -p`.

The tester calls this before reading the implementation, so the tests are an
independent oracle: they come from what the spec promises, not from what the
code happens to do. The nested Claude session gets the spec in its prompt and
nothing else: no tools (``--tools ""``), no project or user settings
(``--restricted``), no MCP servers (``--strict-mcp-config``), run from an empty
temporary directory. It cannot read the repository even if it wanted to.

It answers with one Python test file, which this script validates and writes,
or with a list of spec gaps (exit 3), e.g. when the spec does not name the
function under test. Spec gaps go back to the PM, not into guessed tests.

Usage:
    dev_team spec_to_tests.py --issue 7        (env.sh reads the issue and passes it on stdin)
    python .claude/scripts/spec_to_tests.py --issue 7 --spec spec.md --qa-standards CLAUDE.md

With ``--acceptance`` (during grooming) the file is tests/acceptance/issue_7.py,
which a human approves before the SWE starts (see acceptance.py).

What it reads of the thread: the last groomed specification, then the questions
of QA and the answers posted after it. Never the reports: they describe the code.
Its cost counts in the budget of the /execute (batch.py), on top of the role's own.

Exit codes: 0 tests written, 1 Claude call or validation failed, 2 usage error,
3 spec gaps reported (nothing written).
"""

from __future__ import annotations

import argparse
import ast
import json
import logging
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from batch import Budget, Held

LOG = logging.getLogger("spec_to_tests")
SPEC_HEADING = "## Groomed Specification"
QA_HEADING = "## QA Standards"
CLARIFICATION = re.compile(r"^## (?:Agent Questions \(QA\)|.*\b(?:Answers?|Réponses?)\b.*)$", re.IGNORECASE)
CODE_BLOCK = re.compile(r"```python\n(.*?)```", re.DOTALL)
GAPS_MARKER = "SPEC_GAPS:"

PROMPT = """You are writing acceptance tests from a specification, before seeing any code.
You have no tools and no access to the repository: everything you know is below.

Write ONE pytest module that checks every acceptance criterion and every test
scenario of the specification. Rules:
- Import the code under test exactly as the specification names it (module path,
  function or class names, signatures). Do not invent names.
- One or more tests per acceptance criterion; name tests after what they check.
- Floats: compare with pytest.approx and an explicit tolerance; never ==.
- Use reference values only if the specification or the QA standards give them,
  or if they follow from an identity you can state in a comment (symmetry,
  parity, limits, monotonicity). Never hard-code a number you computed yourself
  without saying how.
- No mocks of the code under test, no print, no network, no files outside tmp_path.
- Type hints and a one-line docstring per test.

If the specification does not give what you need to write a test that imports the
code (module path, names, signatures), or a criterion is too vague to test, do not
guess: answer with a line `SPEC_GAPS:` followed by one bullet per gap, and nothing else.

Otherwise answer with exactly one ```python fenced block containing the whole
module, and nothing after it.

=== SPECIFICATION (issue #{issue}) ===
{spec}
{standards}"""


@dataclass(frozen=True)
class Outcome:
    """What the nested Claude call produced."""

    code: str | None
    gaps: str | None
    cost_usd: float
    raw: str


def extract_section(text: str, heading: str) -> str | None:
    """Return the LAST `heading` section of a markdown text, up to the next H2 heading."""
    starts = [m.start() for m in re.finditer(rf"^{re.escape(heading)}\s*$", text, flags=re.MULTILINE)]
    if not starts:
        return None
    body = text[starts[-1]:]
    nxt = re.search(r"^## ", body[len(heading):], flags=re.MULTILINE)
    return (body[: len(heading) + nxt.start()] if nxt else body).strip()


def clarifications(text: str) -> str:
    """QA's questions and the answers posted after the last specification, or "" """
    after = re.split(rf"^{re.escape(SPEC_HEADING)}\s*$", text, flags=re.MULTILINE)[-1]
    sections = re.split(r"^(?=## )", after, flags=re.MULTILINE)[1:]
    return "\n\n".join(s.strip() for s in sections if CLARIFICATION.match(s.splitlines()[0].strip()))


def main_checkout() -> Path:
    """Where the budget is kept, even from the worktree of a task."""
    proc = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True,
                          encoding="utf-8", errors="replace", check=False)
    common = Path(proc.stdout.strip())
    return common.parent if proc.returncode == 0 and common.name == ".git" else Path.cwd()


def parse_answer(result: str) -> tuple[str | None, str | None]:
    """Split the model's answer into (python code, spec gaps)."""
    if GAPS_MARKER in result:
        return None, result[result.index(GAPS_MARKER) + len(GAPS_MARKER):].strip()
    blocks = CODE_BLOCK.findall(result)
    return (blocks[-1] if blocks else None), None


def validate(code: str) -> None:
    """Raise ValueError unless `code` parses and defines at least one test function."""
    tree = ast.parse(code)
    tests = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    if not tests:
        raise ValueError("no test_ function in the generated module")


def ask_claude(prompt: str, model: str, budget: float, max_turns: int) -> Outcome:
    """Run the sandboxed headless call from an empty temporary directory."""
    cmd = ["claude", "-p", "--model", model, "--output-format", "json", "--tools", "", "--restricted",
           "--strict-mcp-config", "--no-session-persistence", "--max-turns", str(max_turns),
           "--max-budget-usd", str(budget)]
    with tempfile.TemporaryDirectory(prefix="spec-to-tests-") as empty:
        proc = subprocess.run(cmd, input=prompt, cwd=empty, capture_output=True,
                              encoding="utf-8", errors="replace", check=False,
                              timeout=900)
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as err:
        raise RuntimeError(f"claude -p failed (exit {proc.returncode}): {proc.stderr.strip()[-500:]}") from err
    result = str(data.get("result") or "")
    if data.get("is_error") or "Not logged in" in result[:200]:
        raise RuntimeError(f"claude -p failed: {result[:300]}\nIf it says \"Not logged in\", the command ran inside the "
                           "sandbox: run it alone, exactly as documented (no `; echo`, no heredoc)")
    code, gaps = parse_answer(result)
    return Outcome(code, gaps, float(data.get("total_cost_usd") or 0.0), result)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--issue", type=int, required=True)
    parser.add_argument("--spec", type=Path, help="file holding the spec or the issue thread (default: stdin)")
    parser.add_argument("--qa-standards", type=Path, help="CLAUDE.md whose '## QA Standards' section is added")
    parser.add_argument("--out", type=Path, default=Path("tests") / "spec")
    parser.add_argument("--acceptance", action="store_true", help="write tests/acceptance/issue_N.py")
    parser.add_argument("--model", default="sonnet")
    parser.add_argument("--max-budget-usd", type=float, default=0.50)
    parser.add_argument("--max-turns", type=int, default=2)
    parser.add_argument("--force", action="store_true", help="overwrite an existing generated file")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="spec_to_tests: %(message)s")

    text = args.spec.read_text(encoding="utf-8") if args.spec else sys.stdin.read()
    spec = extract_section(text, SPEC_HEADING) or (text.strip() if args.spec else None)
    if not spec:
        LOG.error("no '%s' section found in the input", SPEC_HEADING)
        return 2
    answers = clarifications(text)
    if answers:
        spec += f"\n\n=== QUESTIONS AND ANSWERS ABOUT THIS SPECIFICATION (they complete it) ===\n{answers}"
    standards = ""
    if args.qa_standards and args.qa_standards.exists():
        section = extract_section(args.qa_standards.read_text(encoding="utf-8"), QA_HEADING)
        standards = f"\n=== QA STANDARDS OF THE PROJECT ===\n{section}\n" if section else ""

    target = args.out / f"test_issue_{args.issue}_spec.py"
    if args.acceptance:
        target = Path("tests") / "acceptance" / f"issue_{args.issue}.py"
    if target.exists() and not args.force:
        LOG.error("%s exists; pass --force to regenerate it", target)
        return 2

    budget = Budget(main_checkout())
    try:
        run_id = budget.reserve(args.max_budget_usd, f"issue-{args.issue}", "spec_to_tests")
    except Held as err:
        LOG.error("nothing was run: %s", err)
        return 1
    try:
        outcome = ask_claude(PROMPT.format(issue=args.issue, spec=spec, standards=standards),
                             args.model, args.max_budget_usd, args.max_turns)
    except (RuntimeError, subprocess.TimeoutExpired) as err:
        LOG.error("%s", err)
        return 1  # cost unknown: the budget keeps the whole reservation
    if run_id:
        budget.settle(run_id, outcome.cost_usd)
    LOG.info("cost: %.4f USD", outcome.cost_usd)
    if outcome.gaps is not None:
        print(f"SPEC GAPS (issue #{args.issue}):\n{outcome.gaps}")
        return 3
    if outcome.code is None:
        LOG.error("no python block in the answer: %s", outcome.raw[:500])
        return 1
    try:
        validate(outcome.code)
    except (SyntaxError, ValueError) as err:
        LOG.error("generated module rejected: %s", err)
        return 1

    target.parent.mkdir(parents=True, exist_ok=True)
    header = f'"""Acceptance tests for issue #{args.issue}, generated from the spec alone by spec_to_tests.py."""\n\n'
    body = outcome.code if outcome.code.lstrip().startswith('"""') else header + outcome.code
    target.write_text(body, encoding="utf-8")
    print(target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
