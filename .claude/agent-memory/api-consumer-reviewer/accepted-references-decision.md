---
name: accepted-references-decision
description: Maintainer decision (2026-12-01) that nested references hold only id, name and archivedAt; don't recommend embedding more data
metadata:
  type: project
---

Every nested reference that extends the reference base, such as
`TransactionCategoryReference`, `ItemCategoryReference` and `PayeeReference`,
is `{id, name, archivedAt}`, so a transaction category reference carries no
`type`. DESIGN.md 8.1 says a reference identifies the related record, with
`archivedAt` so a client can show it's archived; anything else comes from the
record's own endpoint in a separate call. A transaction's own `type` field is
unaffected. The documented exceptions in 8.1 are tags, nested as `{id, name}`,
and sizes, nested as `{id, value, unit, archivedAt}`. In 8.9, an item name
conflict carries `itemCategory` as a second nested reference beside
`existing`, and the parent-archived problem carries its own `itemCategory`
reference.

**Why:** the maintainer called keeping references to identifiers deliberate.
**How to apply:** don't suggest adding `type`, counts or other fields to any
reference, and don't flag the tag and size shapes; check only that the
contract reads consistently under the decision.
