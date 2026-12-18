---
name: candidate-issues
description: Candidate issues found in reviews and how many reviews each has appeared in; remove an open entry once the maintainer fixes it; rejected and settled items stay under Accepted
metadata:
  type: project
---

Each open entry carries a count of the reviews it has come up in. Review each
run on its own merits; this list is not a checklist.

Open:

- A 409 or 422 `oneOf` with a closed `discriminator` conflicts with each
  `type` description's advice that clients handle a type the response doesn't
  list: a strict generated union fails on an unknown type. Suggestion. Seen in
  3 reviews (all 2026-12-15). The maintainer declined adding the plain
  `Problem` to each `oneOf`.

Accepted (don't raise again):

- Declined: a shared whitespace class for the name and size `pattern`s. The
  server keeps U+001C-U+001F in names (pydantic-core's trim doesn't remove
  them) but strips them from decimals with `str.strip()`, so the classes
  differ on purpose.

- Declined: saying in 8.7 Notes that a request may send `null` notes or leave
  them out. Don't raise it.
- Declined: saying in Lines that a PUT line without `isDiscounted` resets it
  to `false` and that `null` is refused. Don't raise it.
- Declined: saying whether the `/problems/item-category-not-linked` `errors`
  entry schema requires `pointer` and leaves out `parameter`. Don't raise it.

- Settled: `maxLength` on names and `q` is not a UTF-16 mismatch. JSON
  Schema defines string length as the number of characters (code points,
  RFC 8259), and ajv counts a surrogate pair as one character, so 100
  emoji pass in both the server and a JS client. Don't raise it.

From reviews of the 8.7 "Request bodies" and
"Query parameters" rules:

- Settled: the transaction category PUT body is `{name}` only. A PUT that
  sends `type` is refused as an undeclared field (422 `/problems/validation`).
  8.1 stays "`type` is set on create and isn't taken by a PUT." without
  restating the Request bodies convention; don't ask for it.
- Declined: listing the refused read-only response fields (`id`, `archivedAt`,
  `type`, `total`, nested references) in the design; the client maps a fetched
  record to a request itself.
- Declined: separate POST and PUT line schemas for transactions.
- Settled: `additionalProperties: false` on closed request schemas comes from
  Pydantic's `extra="forbid"` and is already in `openapi.json` (for example on
  `PayeeRequest`), so don't ask for it in the design.
- Settled: the `errors` pointer names each unknown field, and the status and
  problem type are `/problems/validation` (422) through the Conventions
  catch-all.
