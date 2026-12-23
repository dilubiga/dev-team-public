---
paths:
  - "**/*.py"
  - "**/pyproject.toml"
---

# Python Engineering Standards

Apply these rules when generating or refactoring code and tests.

## Design (SOLID)

- **Single Responsibility**: each module/class/function has one clear reason to change.
- **Open/Closed**: extend behavior via composition/inheritance; avoid editing stable code.
- **Liskov Substitution**: subclasses must honor base-class contracts; no surprising pre/post-conditions.
- **Interface Segregation**: prefer small, focused protocols/ABCs over fat interfaces.
- **Dependency Inversion**: depend on abstractions; inject dependencies (constructor/params) instead of hard-coding.

## Language & Stack

- **Python-first** unless the project's `CLAUDE.md` specifies otherwise.
- **Frozen dataclasses** for data containers: `@dataclass(frozen=True)`.
- **Full type hints everywhere**: function signatures, return types, and variables where non-obvious (PEP 484 / PEP 561).
- Prefer `Protocol` / `ABC` for contracts.
- Keep functions small and pure where possible; avoid side effects in utils.

## Style & Quality

- Conform to **PEP 8** (names, spacing, imports, line length ~100).
- Follow **PEP 257** for docstrings (modules, classes, public functions) — use **Google style**.
- Imports: stdlib → third-party → local, separated by blank lines.
- Descriptive variable names; no single-letter variables except loop counters and established math notation
  (e.g., `S`, `K`, `T` in option pricing is fine).
- **No `print()` for logging** — use the `logging` module or return values.

## Linting & Formatting

- Run `run_ruff check --fix .`, `run_black .`, and `run_isort .` before commits.
- Keep the codebase lint-clean at all times.

## Performance

- **Prefer [Polars](https://pola.rs/) over pandas** for all new data-wrangling code.
  - Use the lazy API (`pl.scan_*` / `.lazy()` + `.collect()`) to unlock query optimization.
  - Avoid per-row iteration; express logic through Polars expressions (`pl.col`, `pl.when`, `.over()`, etc.).
- **Pandas** is allowed only when a third-party library requires a `DataFrame`. Convert at the boundary:
  `polars_df.to_pandas()` / `pl.from_pandas(pandas_df)` — keep core logic in Polars.
- **NumPy RNG**: always use `np.random.default_rng()`. NEVER use legacy `np.random.seed()` or bare
  `np.random.*` random calls.
- Prefer NumPy vectorization where Polars expressions don't apply; avoid `.apply` unless strongly justified.
- Benchmark critical paths; avoid premature optimization, but keep scalability in mind.
