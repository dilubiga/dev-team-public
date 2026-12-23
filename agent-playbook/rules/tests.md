---
paths:
  - "tests/**"
  - "**/test_*.py"
  - "**/*_test.py"
  - "**/conftest.py"
---

# Testing Standards (pytest)

- **One behavior per test**; prefer one primary assertion per test.
- Use **Arrange – Act – Assert** with blank lines between sections.
- Name tests descriptively: `test_<unit>__<scenario>__<expected>`.
- Use `expected` and `actual` variable names where applicable.
- Prefer `@pytest.mark.parametrize` with `pytest.param(..., id="...")` for readable cases.
- Use `pytest.raises` for exception testing.
- Use fixtures for reusable setup logic.
- All floating-point comparisons via `pytest.approx()` or `np.testing.assert_allclose()` with explicit tolerances.

## Oracles are read-only

Golden sets and reference values (`tests/golden/**` and any path listed in `.claude/oracles.txt`) are the source of truth. Never edit, move or regenerate them to make a test pass. If a computed value disagrees with an oracle, report both values and stop. Hooks and permissions enforce this; the rule explains why.

## Test Template

```python
def test_<unit>__<scenario>__<expected>():
    # Arrange
    ...
    expected = ...

    # Act
    actual = ...

    # Assert
    assert actual == pytest.approx(expected, rel=1e-10)  # floats: documented tolerance; exact == only for non-floats
```
