---
name: candidate-issues
description: Candidate issues found in reviews and how many reviews each has appeared in; remove an open entry once the maintainer fixes it; rejected and settled items stay under Accepted
metadata:
  type: project
---

Each open entry carries a count of the reviews it has come up in. Review each
run on its own merits; this list is not a checklist.

Open:

- `PayeeRequest.name`, `TagRequest.name`,
  `TransactionCategoryCreateRequest.name` and
  `TransactionCategoryUpdateRequest.name` (and later request name fields)
  declare `minLength: 1`, but the server trims first, so a whitespace-only
  name passes the schema and is refused with a 422. The description says so
  and there is no `pattern`. Suggestion. Seen in 7 reviews (payee, tag,
  transaction category create and PUT, item category PUT, item create,
  item PUT; same shape each time). Planned for OpenAPI polish: a `pattern`
  that needs one non-whitespace character, so don't raise it again until
  that is in the contract.

- `SizeRequest.value`'s `pattern` (`^[0-9]+(\.[0-9]+)?$`) accepts `0`, `0.00`
  and values over 12 digits or 2 decimal places, which the server refuses with
  a 422; only the description states the limits. Suggestion. Seen in 2
  reviews (2026-12-06 item create, 2026-12-10 item PUT). Planned for
  OpenAPI polish: a `pattern` that needs a positive value within those
  limits, so don't raise it again until that is in the contract.

- `POST /item-categories`, `PUT /item-categories/{itemCategoryId}` and
  `POST /items` declare their 422 as the generic `Problem` ("Validation
  Error"), but each can also return `/problems/invalid-reference` (unknown or
  archived `transactionCategoryIds` or `itemCategoryId`, or unknown or another
  user's `tagIds`), and 8.10 wants a `oneOf` with a `discriminator` on `type`
  when an operation can return several problem types with a status. Warning.
  Seen in 5 reviews (2026-12-01, 2026-12-03 on the item category PUT,
  2026-12-06 on `POST /items`, 2026-12-08 on `POST /items` with
  `tagIds`, 2026-12-10 on `PUT /items/{itemId}`).
  Planned for OpenAPI polish: the invalid-reference schema and the `oneOf`
  422s on every write that takes ids, so don't raise it again until those
  are in the contract.

Accepted (don't raise again), from reviews of the 8.7 "Request bodies" and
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
