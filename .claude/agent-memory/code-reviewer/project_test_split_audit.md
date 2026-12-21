---
name: test-split-audit
description: Accepted outcomes of the one-rule-per-test audit (part 3), so they aren't flagged as second rules
metadata:
  type: project
---

The one-rule-per-test audit kept these on purpose; they aren't second rules:

- A success body test asserts the status before the body, such as `status_code == 201` before the created body, even though a separate test checks the 201 with its `Location` header. Checking the status first is part of the body rule.
- A test that compares a page through `expected_page`, such as `test_page_holds_its_records`, asserts `totalItems` and `totalPages` because the tests skill compares a response body whole. `totalPages` has its own test.

**Why:** the maintainer decided both during the audit (2026-12-21).

**How to apply:** when reviewing split tests, read each test's assertions against its single docstring clause and scan docstrings with `ast` for `, and ` and `;` joins to find tests still citing two clauses. Don't flag the two cases above.
