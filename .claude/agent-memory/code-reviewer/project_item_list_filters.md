---
name: project-item-list-filters
description: How GET /items filters are built and tested, and which list fakes record criteria instead of applying them
metadata:
  type: project
---

The item list (`SQLItemRepository.list`) wraps one t-string query joining `items` and `item_categories`, then `SQLLookupResourceLists` pages it. Each filter is an optional t-string fragment (`tstring(t"")` when absent); `?tagId=` is an `EXISTS` on `item_tags` with `ANY(CAST({tag_ids} AS uuid[]))`, and `?transactionCategoryId=` an `EXISTS` on the unarchived `transaction_category_item_categories` links.

- A query parameter that is a `list[...]` is exempt from `SingleValueRoute`'s repeat refusal. `tagId` is `ItemParameters.tag_ids` with alias `tagId`, so `test_list_returns_validation_problem_for_a_filter_id_sent_twice` covers only the single-valued filters.
- Fake repositories' `list` records the criteria in `list_criteria` and returns every owned record; the service test asserts the recorded criteria. SQL filtering is tested through the API against the real database.
