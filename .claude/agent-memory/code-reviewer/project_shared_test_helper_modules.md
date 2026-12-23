---
name: shared-test-helper-modules
description: Where shared test values live (api_calls, problems, common_database_writes, service_helpers, constants, records), and ids kept by hand on purpose
metadata:
  type: project
---

- tests/api_calls.py (renamed from responses.py) holds `post_record`, `put_record`, `EXPECTED_DUMMY_USER` and the success-body helpers; resource API modules bind them with `functools.partial(post_record, PATH)`.
- tests/problems.py holds the `*_TYPE` problem type constants, `SCHEMA_REF_PREFIX`, `documented_problem_content` and `assert_documents_problem_schema`. It is the only module tests/conftest.py registers for assert rewriting (the rule is in the tests skill).
- tests/common_database_writes.py holds `:name` SQL writes that test_schema.py, test_sql_errors.py and test_idempotency.py share; the ARCHIVE_* statements stay in test_schema.py because only it uses them.
- tests/service_helpers.py holds helpers the service test modules share: `expected_record_reference`, used by test_item_categories_service.py and test_items_service.py.
- The fixed probe ids in test_fields.py, test_problems.py and test_routing.py share digits but not roles (nested references, a path id, repeated query values), so keep them per module rather than sharing them. test_pagination.py's sort-order ids and test_me.py's `LOWER_USER_ID` are kept by hand on purpose too.
- `record_id(record, world)` in tests/records.py (the world may be a `World` subclass, such as test_sql_errors' `Refusals`) replaced test_sql_errors' own `record_id`, which merged `vars(alice)` and `vars(refusals)`; test_schema.py also uses it for its parametrized record lookups.
