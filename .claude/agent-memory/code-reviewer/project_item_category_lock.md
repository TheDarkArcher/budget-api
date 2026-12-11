---
name: project_item_category_lock
description: Verified design of SQLItemRepository._lock_active_item_category (FOR SHARE) used by create and update: why it is sound in both orders, the lock order, and that the fake and tests cover it
metadata:
  type: project
---

SQLItemRepository.create and update call `_lock_active_item_category` first: a `SELECT ... FOR SHARE` of the user's active item category, raising InvalidReferenceError({id}) when no row. The service still checks references first (`_check_references`), so the repository error only appears in a race.

- Sound in both orders under READ COMMITTED (the default; no isolation setting in app/): an archive UPDATE takes FOR NO KEY UPDATE, which conflicts with FOR SHARE. Archive first: the create waits, re-reads the committed row and sees `archived_at`. Create first: the archive UPDATE waits, and the cascade statements that follow take a new snapshot and see the committed item.
- No deadlock found: every path locks category, then item rows, then sizes (archive cascade, unarchive, create, PUT). The item's FK check takes KEY SHARE on the category, compatible with and already covered by the FOR SHARE.
- FakeItemRepository.create and update check the item category first (_check_item_category), as the SQL repository does, so the fake and SQL agree on a missing item with an invalid category.
- tests/test_items_repository.py covers both orders of the race for create and for update, with the carol fixture; no test gap remains.

**Why:** the lock's soundness in both orders and its lock order were analysed in depth, and the concurrency tests now cover both orders, so the analysis needn't be repeated.

**How to apply:** treat the lock as verified when reviewing later changes; check only what changed, and any new code that locks item categories and items (such as an item archive or unarchive) must keep the category-then-items lock order.
