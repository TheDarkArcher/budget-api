---
name: project_item_category_lock
description: Verified item category locks in SQLItemRepository (create, update, archive, unarchive): why each is sound, the lock order, an accepted race, and the tests that cover them
metadata:
  type: project
---

SQLItemRepository locks an item's item category so an item category archive or unarchive running at the same time can't leave an item in a state the rules don't allow, or deadlock with it.

- `create` and `update` call `_lock_active_item_category` first: a `SELECT ... FOR SHARE` of the user's active item category, raising InvalidReferenceError({id}) when no row. The service still checks references first (`_check_references`), so the repository error only appears in a race.
- `archive` calls `_lock_item_category_of_item` first: a separate `FOR SHARE` statement that locks the item's category whatever its state. Without it, an item archive holding the item row and wanting its sizes, and a category cascade holding the sizes and wanting the item row, deadlock. It is a separate statement because one statement locking both rows doesn't guarantee which is locked first.
- `unarchive` calls `_lock_item_category_of_item` first, as `archive` does, then runs a CTE with `FOR UPDATE OF items` that checks `item_categories.archived_at IS NULL` without locking the category. Verified: the next statement's snapshot sees a category archive that committed while the lock waited; two concurrent unarchives both take the compatible FOR SHARE, the second waits on the item row and then finds it no longer archived; a cascade only touches active items and waits on the category, holding nothing the unarchive wants, so no deadlock.
- Sound under READ COMMITTED (the default; no isolation setting in app/): a category archive UPDATE takes FOR NO KEY UPDATE, which conflicts with FOR SHARE, so whichever side starts first, the other waits and then sees its committed result.
- Lock order: category, then item rows, then sizes, for create, PUT, item archive and the category cascades.
- Accepted race: `_lock_item_category_of_item` reads the item's category under one snapshot, so an item archive racing a PUT that moves the item to category B, and an archive of B, could still deadlock. PostgreSQL detects it and aborts one with a 500. It needs all three at once, so it is accepted.
- FakeItemRepository.create and update check the item category first (_check_item_category), as the SQL repository does.
- tests/test_items_repository.py covers both orders of the race for create and for update, an item category archived while an item is archived and while one is unarchived, using the carol fixture.

**Why:** these locks and their order were analysed in depth, and the concurrency tests cover each one, so the analysis needn't be repeated.

**How to apply:** treat the locks as verified when reviewing later changes; check only what changed. New code that locks item categories and items must keep the category-then-items-then-sizes order, using a separate statement when the order matters, and shouldn't re-raise the accepted race.
