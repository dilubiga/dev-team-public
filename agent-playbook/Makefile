# Top-level Makefile for the agent-playbook repo.
#
# Targets:
#   build   — assemble agents/<role>.md and chatmodes/<role>.chatmode.md
#             from agents/_body/<role>.body.md (run after editing a body).
#   test    — run all bats + pytest suites.
#   check   — re-run `build` and fail if working tree changes (CI gate).
#   clean   — remove generated chatmodes (agents/ are committed).

.PHONY: build test test-evals eval eval-dry-run eval-report eval-compare eval-rescore test-demo test-demo-hooks test-supply-chain deps-ci test-hooks test-tracker test-tracker-bats test-tracker-pytest coverage-tracker test-scripts check clean require-bats lint

build:
	@bash scripts/build-prompts.sh

test: test-tracker test-scripts test-hooks test-evals test-demo test-demo-hooks test-supply-chain

# The example project the team is demonstrated on (examples/bs-demo).
test-demo:
	@cd ../examples/bs-demo && python -m pytest -q

test-hooks:
	@python -m pytest hooks/tests/ -q

# Before/after evals of the team on real tasks (evals/README.md). The tests use a
# fake launcher: no model call. `make eval` calls Claude and costs real money.
test-evals:
	@python -m pytest evals/tests/ -q

REPS ?= 3
OUT ?= evals/results/run.jsonl
eval-dry-run:
	@python evals/run_eval.py --tasks-dir "$(TASKS)" --reps $(REPS) --dry-run

eval:
	@python evals/run_eval.py --source "$(SOURCE)" --tasks-dir "$(TASKS)" --reps $(REPS) --out $(OUT) $(EVAL_ARGS)

eval-report:
	@python evals/report.py $(OUT)

eval-compare:
	@python evals/report.py $(BEFORE) $(AFTER)

eval-rescore:
	@python evals/rescore.py --tasks-dir "$(TASKS)" $(OUT) $(OUT:.jsonl=.rescored.jsonl)

# Phase 2 demo, offline half: pipes payloads into the deployed hooks (no API call).
# The live half (claude -p on haiku) is `python scripts/demos/phase2.py`.
test-demo-hooks:
	@python scripts/demos/phase2.py --offline --out /dev/null

test-tracker: test-tracker-bats test-tracker-pytest

test-tracker-bats: require-bats
	@bash lib/tracker/tests/run.sh

# Which lines of lib/tracker/*.sh the tests run. Fails under 80 %.
coverage-tracker: require-bats
	@python lib/tracker/tests/coverage.py --min 80

# Pytest target runs only if there are .py test files under lib/tracker/tests/.
test-tracker-pytest:
	@if ls lib/tracker/tests/test_*.py >/dev/null 2>&1; then \
		python -m pytest lib/tracker/tests/ -v; \
	else \
		echo "test-tracker-pytest: no Python tests yet — skipping."; \
	fi

test-scripts: require-bats
	@bats scripts/tests/
	@python -m pytest scripts/tests/ -q

# Supply-chain scan of the repository itself (exit 1 on any HIGH finding).
test-supply-chain:
	@python scripts/ioc_scan.py ..

# Pinned, hash-checked test tools (the same lock CI installs).
deps-ci:
	@python -m pip install --require-hashes --only-binary :all: -r requirements-ci.txt

# Fail fast with an install hint instead of a cryptic "command not found".
require-bats:
	@command -v bats >/dev/null 2>&1 || { \
		echo "ERROR: bats not found. Install with one of:"; \
		echo "  npm install -g --ignore-scripts bats@1.11.1  (any OS with Node; pinned, no install scripts)"; \
		echo "  sudo apt-get install bats (Debian/Ubuntu)"; \
		echo "  brew install bats-core   (macOS)"; \
		exit 2; }

lint:
	@shellcheck -S warning scripts/*.sh scripts/lib/*.sh lib/tracker/*.sh hooks/*.sh
	@python -m ruff check --line-length 120 hooks/ scripts/ evals/

# Re-run build and fail if the working tree changes (CI gate).
check: build
	@if ! git diff --quiet -- agents/ chatmodes/ copilot/ copilot-instructions.md; then \
		echo "ERROR: 'make build' changed tracked files. Re-run it locally and commit."; \
		git --no-pager diff -- agents/ chatmodes/ copilot/ copilot-instructions.md; \
		exit 1; \
	fi

clean:
	@rm -rf chatmodes/
