# Project: bs-demo

<!-- Keep this file under 150 lines including the QA Standards block below.
     Coding standards live in .claude/rules/ (loaded by path); setup notes in .claude/PORTING.md. -->

## Overview
Tiny Black-Scholes-Merton pricer (price, delta, vega, implied vol) used to exercise the agent-playbook
dev team end to end. Its oracle is an independent 50-digit implementation, so numerical mistakes can't hide.

## Tech Stack
Python ≥ 3.10, stdlib only at runtime (`math`); pytest, ruff, mypy (strict). `mpmath` only for `tools/make_golden.py`.

## Commands
<!-- `run_*` and `tracker_*` come from .claude/env.sh, loaded by a SessionStart hook. In your own terminal: `source .claude/env.sh` -->
- Test: `run_pytest -q`
- Lint / format: `run_ruff check . && run_black --check . && run_isort --check .`
- Verify before committing: `/verify`
- Run the pipeline: `/execute`

## Architecture
- `src/bs_demo/pricing.py` — `OptionSpec` (frozen dataclass) + `price`, `delta`, `vega`, `implied_vol`
- `tests/test_pricing.py` — golden-driven tests with explicit tolerances
- `tests/golden/bs_reference.json` — **oracle, read-only**; regenerated only by a human via `tools/make_golden.py`

## Non-obvious Conventions
- Vega is per unit of volatility (not per 1 vol point).
- Rates and dividend yields are continuously compounded; maturities in years.

## Team
Seven agents in `.claude/agents/`: product-manager (grooms, accepts), software-engineer (implements),
tester (tests from the spec, verdict), qa-reviewer (read-only review), technical-writer (docs),
oncall-engineer (CI, repo setup), refactoring-reviewer (refactoring roadmap).
Process: `_docs/PROCESS.md`. Coding standards: `.claude/rules/`. Oracles (read-only): `.claude/oracles.txt`.

## QA Standards

### Numerical Precision
- All floating-point comparisons MUST use `pytest.approx()` or `np.testing.assert_allclose()` with
  **explicit absolute or relative tolerances**. No bare `==` comparisons on floats.
- Document the tolerance and its justification in the test (e.g., `# 1bp tolerance for Black-Scholes`).

### Reference Values
- Every pricing function MUST be tested against at least one **known analytical solution** or
  **published benchmark value** (textbook, academic paper, or Bloomberg reference).
- The test must cite the source (comment with author/year/page or formula name).
- Example: Black-Scholes at-the-money call with S=K=100, T=1, r=0.05, σ=0.2 = 10.4506 (Hull, 10th ed.)

### Boundary Conditions
Every pricing function must include tests for:
- **At-the-money** (S ≈ K): verify price is reasonable, Greeks are near their ATM limits
- **Deep in-the-money** (S >> K for calls): price approaches intrinsic value
- **Deep out-of-the-money** (S << K for calls): price approaches zero
- **Zero volatility** (σ → 0): price equals discounted intrinsic value
- **Zero time-to-expiry** (T → 0): price equals intrinsic value (max(S-K, 0) for call)
- **Very long expiry** (T → ∞): price bounded by underlying price (call ≤ S)

### Arbitrage Constraints
Verify these mathematical relationships hold:
- **Non-negative prices**: `price >= 0` for all inputs
- **Put-call parity**: `C - P = S * exp(-q*T) - K * exp(-r*T)` (within numerical tolerance)
- **Monotonicity in strike**: call price decreases as K increases; put price increases as K increases
- **Monotonicity in maturity**: for European options, longer maturity ≥ shorter maturity price (usually)
- **Upper/lower bounds**: call price ≤ spot; put price ≤ strike * exp(-r*T)

### Greeks Validation
If Greeks (delta, gamma, vega, theta, rho) are implemented:
- Verify each Greek against a **finite-difference bump** with step size h:
  - Delta: `(price(S+h) - price(S-h)) / (2h)` where h ≈ 0.01 * S
  - Vega: `(price(σ+h) - price(σ-h)) / (2h)` where h ≈ 0.001
- Tolerance for FD check: relative tolerance ≤ 1e-4 (or document if larger is justified)
- Verify sign conventions: call delta ∈ (0, 1), put delta ∈ (-1, 0), gamma > 0, vega > 0

### Monte Carlo Reproducibility
- Any Monte Carlo test MUST use `np.random.default_rng(seed)` with an explicit integer seed.
- The test must be deterministic: running it twice must produce exactly the same result.
- Never use `np.random.seed()` (legacy) or bare `np.random.*` calls.
- For convergence tests: run with N=10_000 paths minimum; document expected variance.

### Performance
- Pricing functions on standard scalar inputs must complete in **< 1 second per call**.
- If a function is expected to be slow (e.g., Monte Carlo with 100k paths), document the expected
  runtime in a comment and mark the test with `@pytest.mark.slow`.
- Vectorized functions (pricing a strip of options) must complete in < 5 seconds for N=1000.

### Data Types
- Use `float` for prices, rates, and vol. Never use `int` for financial quantities that can be fractional.
- Use `np.float64` explicitly when precision matters.
- Polars columns for financial time series: use `pl.Float64`, never `pl.Float32` for pricing data.

## Agent Configuration
<!-- Machine-read keys: env.sh, init-project.sh and the agents parse these lines.
     Meaning of each key and allowed values: .claude/PORTING.md §3. -->
batch_size: 2
tracker: file
agent_variant: file

### GitHub Project (github-issues mode only)
github_project_action:
github_project_name:
github_project_number:
<!-- project: [OWNER]/N -->
<!-- repo: [OWNER]/[REPO_NAME] -->

### Azure DevOps Project (azure-boards mode only)
azdo_org:
azdo_project:
azdo_repo:
azdo_area_path:
azdo_iteration_path:
azdo_work_item_type:

# Compact instructions
When compacting, keep: architecture decisions and their reasons; every numerical discrepancy
(computed vs. expected value, tolerance, source); the state of each open issue (id, pipeline
state, blockers, QA cycle); failing tests with their error. Drop: raw command output, file
listings, passing test logs, and exploration that led nowhere.
