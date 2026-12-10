---
name: project_item_update_sizes
description: Verified design of SQLItemRepository.set_sizes/set_tags for PUT /items, including why its FOR UPDATE lock is sound
metadata:
  type: project
---

PUT /items/{itemId} replaces sizes and tags in the repository (set_sizes, set_tags), with the service doing the archived, size count and reference checks and the name update first.

- set_sizes locks the removed active sizes with `FOR UPDATE`. This is sound: a transaction line insert takes `FOR KEY SHARE` on its `item_sizes` row through the `transaction_lines.item_size_id` foreign key, and `FOR UPDATE` conflicts with it. The archive and delete statements that follow run in READ COMMITTED, so they see any line committed while the lock waited.
- Size matching relies on the `(item_id, size_value, size_unit)` unique constraint comparing numerically, so `500` and `500.00` match. `ON CONFLICT ... DO UPDATE SET archived_at = NULL WHERE archived_at IS NOT NULL` unarchives and leaves active sizes untouched.
- Tests set up "a transaction line uses this size" with the `use_size` helper in `tests/records.py`, which inserts a transaction line using the size. The rule for removed sizes is enforced in the repository, as DESIGN.md 4.6 says, and tested in `tests/test_items_repository.py`, including a concurrency test of the `FOR UPDATE` lock. The fakes don't model it.

**Why:** these were checked in depth once and found correct; don't re-derive them.

**How to apply:** treat the lock and matching as verified when reviewing later changes to these methods, and look only at what changed.
