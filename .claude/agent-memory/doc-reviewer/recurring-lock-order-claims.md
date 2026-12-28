---
name: recurring-lock-order-claims
description: How to verify DESIGN.md's lock order rule - locks that are easy to miss when a change states or relies on it
metadata:
  type: project
---

DESIGN.md's **Lock order** decision covers six kinds of record, including the locks updates, deletes and triggers take on them, so check it against more than the repositories' `FOR ...` statements (first reviewed 2026-12-28).

- Foreign key checks lock the referenced row, including `items`, `tags` and `users`. A RESTRICT check also locks a referencing row it finds: in an item category delete, it locks an item after the cascade has locked the links.
- The link trigger `prevent_archived_link_change` locks both categories for each link added or changed, so an item category create or PUT must lock its transaction categories before writing to meet the order.
- A create sent with an `Idempotency-Key` locks keys before anything else it creates. Idempotency keys, tags and transactions are outside the six kinds.
- An item delete locks no item category, and a PUT locks only the category in its body. A lock on an item's current category alone therefore doesn't make a delete, or a PUT that moves the item, wait.
- Known exception, left out of the document: a refused item category delete locks its links before an item.

**Why:** absolute claims like "every lock" fail on paths no `FOR` clause shows.

**How to apply:** re-check these whenever the rule or a locking path changes; see [[recurring-design-checklist-drift]].
