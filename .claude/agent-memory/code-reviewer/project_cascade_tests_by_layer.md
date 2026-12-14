---
name: cascade-tests-by-layer
description: Where item category archive cascade and link tests live after the layer split; what the API tests still check
metadata:
  type: project
---

Item category archive/unarchive cascade (DESIGN 4.6) is tested in two places:
- tests/test_item_categories_service.py: the service's decisions, with fakes (the archive time it passes down, restoring what was archived with the category, no cascade for a category that is already archived or already active).
- tests/test_items_repository.py: archive_in_category and unarchive_in_category against the real database. They sit at the end of the "Archive and unarchive" section, and the unarchive tests mirror the archive pair: one restores what was archived at the time given, one leaves what was archived at another time.

Link edits (set_transaction_categories) and "archive/unarchive leave the category's links as they are" are in tests/test_item_categories_repository.py. The same links rule for transaction categories is in tests/test_transaction_categories_repository.py.

**Why:** the maintainer wanted item category tests to match the item tests, one rule per layer. API tests check responses only, not item, size or link rows.

**How to apply:** don't ask for DB-row assertions or cascade cases in the item category API or service tests; the repository modules cover them. The sections of tests/test_item_categories_repository.py are ordered to match tests/test_items_repository.py ("Set transaction categories" before "Archive and unarchive"), not the SQL class's method order, so don't flag that order.
