---
name: tests
description: Conventions for this repository's pytest tests - which behaviour to test and in which layer, comparing whole bodies, the shared helpers in tests/, parametrizing, naming, module order and regression tests. Use whenever writing, changing or reviewing a test or a test helper.
---

# Writing tests

What to test, and how regression tests are written, is set by the Tests section of `AGENTS.md` and the Testing section of `docs/DESIGN.md`. This skill follows them; where it differs from either, they win. The conventions for how much one test covers, assertions, helpers, parametrizing, names and module layout are this skill's own.

## What to test
- Before writing a test, name the rule in `docs/DESIGN.md` it covers and the layer that enforces it: the rule's *Enforced in* note, or for a rule without one, the layer its section describes. If no rule covers the behaviour, leave the test out, or ask whether the design should state it.
- Give the test a docstring naming that rule, in the design's wording: `"""DESIGN.md <section heading>: <the rule>."""`. Where DESIGN.md has two sections with the same heading, write the heading as DESIGN.md does when it refers to one of them, such as `Transactions (Domain Rules)` or `Tooling (Engineering Practice)`. A guard test names the rule its data supplies, and a regression test names the Regression tests entry of the Testing section.
- Test each rule in the layer that enforces it, with the kind of test the Testing section describes for that layer, covering only what that layer decides.
- Each test covers one rule, and its name says which rule it covers. Other records the test sets up may only show that rule applying, such as a record a cascade changes beside one it must leave alone. A second rule, such as what a call returns besides what it changes, gets its own test.
- A guard test adds to the tests of a rule in `docs/DESIGN.md` by covering the data that supplies the rule, such as the default categories. It makes a mistake in that data, such as a misspelt entry, fail loudly instead of passing unnoticed. It either checks the data itself, or feeds the code a mistaken entry and checks that it raises an error. The rule's own tests still check that the rule holds.
- Apply the same check to a suggestion, from a reviewer or anyone else, to add coverage.
- Write a regression test as the Regression tests entry in the Testing section describes. Put the mark on the test, since pytest ignores marks on fixtures.

## Assertions
- Compare a response body whole with `==`, so a failure shows every differing, missing and extra member at once.
- Strip values that can't be predicted with a helper rather than inline: `without_error_details` for Pydantic's error messages, `with_parsed_archive_time` for archive times. A new kind of unpredictable value gets a helper that checks the value is present, and of the right type where that matters, then removes or parses it.
- Check fields one by one only when no strip helper can work, and say why in a comment.
- The OpenAPI document is the exception: a test checks the parts of it that the test covers.

## Shared helpers
Reuse a shared helper before writing a value or check out by hand. The shared helpers are the modules in `tests/` other than the `test_` modules, and the fixtures in `tests/conftest.py`; each module's docstring says what it is for. A new helper module opens with a docstring like theirs.

When the same value, query or check is written out a second time, move it into a helper: in the module when only that module uses it, or in a shared helper module when several modules use it, or every resource will.

A helper module that uses `assert` is registered in `tests/conftest.py` with `pytest.register_assert_rewrite`, so its failures show the compared values.

## Names
- A test of an error names the problem it returns, such as `..._returns_not_found_problem` or `..._returns_validation_problem`, since several problem types share a status. Where one error wins over another, the name says so with `..._even_if_...`.
- A helper's name says what kind of value it returns: `expected_...` for a value a test expects, `..._count` for a count.
- A value a test builds to compare against is named `expected`, or `expected_...` when there are several. A value the code under test returns is named for what it is, such as `renamed`, and is compared against the expected value, never used as its own expected value. The exception is a returned value read back as the reference for other values, such as an archive time a cascade's records must share: name it `expected_...`.
- A fixture that adds a record to the fake database takes a name no database fixture uses, such as `beverages` where the database fixtures have `drinks`, and the record's name matches the fixture's. A shared name would hide whether a test's record is a fake or a database row.
- A test of a name rule, such as a name conflict, a case-insensitive match or a record keeping its own name, creates the records whose names the rule turns on in the test itself, under names no fixture uses, so those names are visible in the test. Fixtures supply only the records whose names don't matter to the test. There are two exceptions. Tests may rely on the names of the records `make_world` inserts, since they're a fixed set. A module fixture built only for the tests of one name rule may insert the records those tests share, as long as each test's cases list the names it expects to match; the names that must not match need only be in that fixture.

## Parametrizing
- Parametrize cases that test one rule, enforced in one place, and differ only in their data. Cases that test different rules get separate tests, even when the response is the same, so each test's name says which rule it covers.
- When each value reads well as a test id, such as `"GET"` or `"Dairy"`, list the values plainly: `@pytest.mark.parametrize("method", ["GET", "POST"])`.
- For other values, such as a dict body, a long string, an exception or several arguments, wrap each case in `pytest.param(..., id="...")`, so its id sits beside its value.
- Write an id as words separated by spaces, not hyphens or underscores, such as `id="trailing zeros"`. A word keeps its own spelling, such as a field (`pageSize`), a header, an acronym (`JSON`) or a hyphenated word (`non-ASCII`): `id="pageSize zero"`, `id="malformed JSON"`.
- When a case needs records the fixtures insert, such as another user's id, parametrize a plain label and build the value with a helper function. Call that helper from every test parametrized over those labels.

## Module layout
Order a test module's top-level code as constants, helper classes, helper functions, fixtures, then tests. A constant built from a helper class follows that class.

Split a module whose tests fall into more than one group into sections. A module whose tests form one group has no banners, whatever else it holds.

- A banner opens each section. Its title has three spaces of padding on each side, and its `=` lines are as wide as the title line:

  ```python
  # ===============
  # |   Repeats   |
  # ===============
  ```

- Put two blank lines before and after a banner, or one before it when it follows the imports.
- A `Probe …` section comes first when the module has probe routes. It holds the module's constants, probe models and probe routes; the order above applies within each section.
- A `Helpers and fixtures` section follows. When the module has no `Probe …` section, it also holds the constants.
- Each group of tests then has its own section. Order these sections to follow the code the module tests: the endpoints of an API module, the functions of a service module or the methods of a repository class. A section that covers several of them goes where the first one falls. A module that tests no single code module orders its sections as reads best.
- When a section tests the same call on a record in the same state twice, once for what it returns and once for the state it leaves, put the test of what it returns first. For example, `test_delete_returns_no_content` comes before `test_delete_removes_the_payee`, and `test_archive_payee_returns_an_archived_payee_unchanged` before `test_archive_payee_leaves_an_archived_payee_unchanged`.
