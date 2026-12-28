---
name: project-archive-cascade
description: How item category archive and unarchive cascade to items and sizes - what the repository returns, the not-found fallback, size scoping and the unarchive lock
metadata:
  type: project
---

- The item category repository's archive and unarchive return the category with the time the cascade uses: the new archive time, or on unarchive the time the category had been archived at. The service passes that time to ItemRepository.archive_in_category or unarchive_in_category.
- When the repository returns None, the service falls back to get_item_category, so a repeat does no cascade and another user's category gives not found.
- Sizes have no user_id. archive_sizes and unarchive_sizes scope ownership through a join to items; the category cascades instead pass the ids returned by their user-scoped items update to the sizes update.
- The prevent_archived_change triggers fire only on rows already archived and allow unarchiving, so the cascade's update order isn't needed to pass them; it is needed for the lock order (see [[project_item_category_lock]]). No trigger checks a parent's state.
- Unarchive locks the category row with a FOR UPDATE CTE, so of two concurrent unarchives only one cascades.

**Why:** The design (section 4.6) has the service enforce the cascade: children get the archive time of the record that started it, and unarchiving restores what was archived with it.

**How to apply:** When items or sizes get their own archive and unarchive endpoints, check that they reuse the item repository's methods, and that unarchiving an item in an archived item category is refused by the service (DESIGN section 4.6).
