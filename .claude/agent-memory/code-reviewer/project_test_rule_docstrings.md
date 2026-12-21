---
name: test-rule-docstrings
description: Every test has a `DESIGN.md <heading>: <rule>.` docstring; how to audit them and which mismatches recur
metadata:
  type: project
---

Every test function has a docstring `"""DESIGN.md <section heading>: <rule>."""`, wrapped over several lines when long. DESIGN.md repeats two headings, so cite them as `Transactions (Domain Rules)` or `(API Design)` and `Tooling (Engineering Practice)`, as DESIGN.md does. The other headings are unique.

**Why:** each failing test should point at the single design rule it covers.

**How to apply:** when reviewing a docstring diff:
- List `file|test|docstring` with `uv run python` and `ast` (the tests use t-strings that older Python can't parse), and write the list to the scratchpad.
- Read the list against DESIGN.md. Open a test's body only when its cited rule looks off.
- Check each cited heading against `grep -n '^#' docs/DESIGN.md`.

Mismatches seen:
- A cite that names the neighbouring rule (a restore into a missing database cites "loads the named dump" instead of "A missing database is created for the restore").
- A cite that joins two bullets with "and" or "with" (a size pattern test citing "above 0, with at most 2 decimal places").
- A paraphrase the design doesn't contain ("each refusal returns the problem type the Problem types table gives it").
- A guard-style test whose behaviour the design never states, citing the nearest rule.
- A docstring wrapped at a hyphen reads "current- user" once joined; reflow it.
- A comment placed above the docstring; the docstring comes first.
