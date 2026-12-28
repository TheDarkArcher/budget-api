---
name: project_item_category_lock
description: Verified locks in item writes (SQLItemRepository create, update, archive, unarchive) and in item category create and PUT: why each is sound, the lock order, and the tests that cover them
metadata:
  type: project
---

SQLItemRepository locks an item's item category so an item category archive or unarchive running at the same time can't leave an item in a state the rules don't allow, or deadlock with it.

- `create` and `update` call `_lock_active_item_category` first: a `SELECT ... FOR SHARE` of the user's active item category, raising InvalidReferenceError({id}) when no row. The service still checks references first (`_check_references`), so the repository error only appears in a race.
- `archive` calls `_lock_item_category_of_item` first: a separate `FOR SHARE` statement that locks the item's category whatever its state, so an item archive and a category cascade wait for each other at the category. It is a separate statement because one statement locking both rows doesn't guarantee which is locked first.
- `unarchive` calls `_lock_item_category_of_item` first, as `archive` does, then runs a CTE with `FOR UPDATE OF items` that checks `item_categories.archived_at IS NULL` without locking the category. Verified: the next statement's snapshot sees a category archive that committed while the lock waited; two concurrent unarchives both take the compatible FOR SHARE, the second waits on the item row and then finds it no longer archived; a cascade updates the item category before any item or size, so while it waits for the unarchive's FOR SHARE it holds nothing the unarchive wants, so no deadlock.
- Sound under READ COMMITTED (the default; no isolation setting in app/): a category archive UPDATE takes FOR NO KEY UPDATE, which conflicts with FOR SHARE, so whichever side starts first, the other waits and then sees its committed result.
- Lock order: item category, then item rows, then sizes, for create, PUT, item archive and unarchive, and the category cascades. The cascades update the items first and pass their returned ids to the sizes update. `delete` doesn't lock the category: it locks the item, then its sizes through the foreign key's cascade, so a category cascade that locked sizes first would deadlock with it.
- `_lock_item_category_of_item` reads the item's category under one snapshot, so an item archive racing a PUT that moves the item to category B can leave B unlocked. An archive of B then waits on the item row before it locks any sizes, so the two don't deadlock.
- FakeItemRepository.create and update check the item category first (_check_item_category), as the SQL repository does.
- tests/test_items_repository.py covers both orders of the race for create and for update, an item category archived while an item is archived and while one is unarchived, and an item category archived and unarchived while an item is deleted, using the carol fixture.

**Why:** these locks and their order were analysed in depth, and concurrency tests cover the locks, so the analysis needn't be repeated. No test covers the race with a PUT that moves the item.

**How to apply:** treat the locks as verified when reviewing later changes; check only what changed. New code that locks item categories and items must keep the item category, then items, then sizes order, using a separate statement when the order matters.

**Item category create and PUT** (reviewed 2026-12-28): `create_item_category` and `update_item_category` lock before writing anything: `_lock_and_check_transaction_categories` calls `TransactionCategoryRepository.lock_all`, which locks all of the user's transaction categories (`ORDER BY id FOR SHARE`), per the "Lock order" entry in DESIGN.md Decisions. The link trigger `prevent_archived_link_change` locks both of a link's categories FOR SHARE on every link write, except a delete cascaded from a category's delete. A transaction category not locked beforehand is therefore locked by the trigger after the item category, and not in `id` order. All are locked, not only the linked and requested ones, because on update a second PUT of the same item category can't see a link the first hasn't committed. Accepted: a transaction category created after the lock statement is still missed if the other PUT links it and commits first. A create needs only the requested ones but shares the method. tests/test_item_categories_repository.py covers the create's `id` order, and the PUT waiting for the delete of a linked and of an unlinked transaction category.
