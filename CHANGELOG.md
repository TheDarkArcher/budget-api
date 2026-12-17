# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
Breaking changes are listed under their own **Breaking** heading.

## [Unreleased]

### Added

- Health endpoints at the root, outside `/api/v1`: `GET /health/live` checks
  only that the process responds, and `GET /health/ready` checks each
  subsystem, returning 200 when all pass and 503 when any fail. Both report
  the version and build label.
- The v1 database schema: users, transaction categories, item categories,
  payees, tags, items with their sizes and tags, transactions with their
  lines, idempotency keys, and the `transaction_totals` and
  `items_information` views.
- Configuration from environment variables, documented in `.env.example`.
- Docker Compose setup with PostgreSQL 18 and a one-off `migrate` service.
- Interactive API documentation at `/docs` and the OpenAPI schema at
  `/openapi.json`. The served schema reports the running build's label as its
  version, e.g. `0.1.0-dev.11+23e3a68`.
- The OpenAPI schema committed as `openapi.json`, with the plain version, so
  clients can generate their API types from it without running the API.
- Every operation in the OpenAPI schema has an explicit camelCase
  `operationId`, such as `getCurrentUser`, a short summary and a description
  written for clients, so generated clients get readable method names.
- User provisioning: a new user is given the default transaction categories
  (Salary, Groceries, Rent and Bills), item categories (Food & Drink,
  Household, Personal Care and General / Other) and the links between them.
- A dummy user that acts as the system's sole user until full user
  management exists. It is provisioned with the default categories and
  links.
- Seeding of the dummy user: `docker compose run --rm migrate` seeds it after
  upgrading the database, and `uv run poe seed` does the same outside Docker.
  Seeding again leaves the existing dummy user unchanged.
- `GET /api/v1/me`, which returns the current user's id and name. Every
  request to a versioned API path, such as `/api/v1`, acts as the dummy
  user. If the dummy user doesn't exist, the request is refused with a 403
  problem before it is routed or parsed, whatever else is wrong with it.
- Error responses as RFC 9457 problem details (`application/problem+json`),
  documented in `openapi.json`. 409 and 422 responses carry a named `type`,
  such as `/problems/name-conflict` or `/problems/validation`, so clients
  can tell them apart; every other status uses `about:blank`. Validation
  problems list each problem in an `errors` entry that points into the body
  or names the query or header parameter. A malformed id in the path returns
  404, so an operation whose only input is its path documents no 422. An
  unexpected error returns a 500 problem with no internal detail.
- Cross-origin requests from the origins listed in `CORS_ALLOWED_ORIGINS`,
  so a browser frontend served from another origin can call the API.
  Browsers may send the `Content-Type` and `Idempotency-Key` headers and can
  read the `Location` header of a response.
- A query parameter sent more than once to a versioned API path is refused,
  unless it takes a list of values. The refusal is a `/problems/validation`
  problem whose `errors` entry tells the client to send it only once.
- Database backups: `uv run poe backup` dumps the database to a timestamped
  file in `backups/`. Dumps are readable only by their owner.
- Database restores: `uv run poe restore <file>` restores a dump. A restore
  refuses while anything is connected to the database. An empty database is
  replaced without asking, and recreated empty if the restore fails. A
  database that isn't empty is only replaced with `--force`, and is kept
  until the restore succeeds.
- Payee endpoints under `/api/v1/payees`: list, create, get, update
  (`PUT`), delete, archive and unarchive, each scoped to the current user,
  so another user's payee returns 404. Payee names are unique per user,
  ignoring case and including archived payees; a clashing name returns a
  `/problems/name-conflict` problem whose `existing` member names the payee
  that has it. Updating an archived payee returns `/problems/archived`, and
  deleting a payee a transaction uses returns `/problems/in-use/transaction`.
  Archiving an archived payee, or unarchiving an active one, changes nothing,
  so either request is safe to repeat.
- Tag endpoints under `/api/v1/tags`: list, create, get, update (`PUT`)
  and delete, each scoped to the current user, so another user's tag
  returns 404. Tags are deleted rather than archived, so they have no
  archive endpoints, no `archivedAt` and no `archived` list filter. Tag
  names are unique per user, ignoring case; a clashing name returns a
  `/problems/name-conflict` problem whose `existing` member names the tag
  that has it. Deleting a tag removes it from the items it's on.
- Transaction category endpoints under `/api/v1/transaction-categories`:
  list, create, get, update (`PUT`), delete, archive and unarchive, each
  scoped to the current user, so another user's category returns 404. Each
  category is `income` or `expense`; its `type` is set on create and can't
  be changed, so an update's body doesn't take it, and the list takes a
  `type` filter. Category names are unique per user, ignoring case and
  including archived categories; a clashing name returns a
  `/problems/name-conflict` problem whose `existing` member names the
  category that has it. Updating an archived category returns
  `/problems/archived`. Deleting a category a transaction uses returns
  `/problems/in-use/transaction`; otherwise, deleting an active category
  linked to an active item category returns `/problems/in-use/item-category`.
  Deleting a category removes its links to item categories. Archiving or
  unarchiving a category leaves its links in place, and archiving an
  archived category, or unarchiving an active one, changes nothing, so
  either request is safe to repeat.
- Item category endpoints under `/api/v1/item-categories`: list, create, get,
  update (`PUT`), delete, archive and unarchive, each scoped to the current
  user, so another user's item category returns 404. Create and update take
  `transactionCategoryIds`, at least one and each only once; an unknown,
  another user's or archived transaction category returns a
  `/problems/invalid-reference` problem with an `errors` entry pointing at
  each one. Responses list the linked active transaction categories as
  `transactionCategories`, while list rows hold only `id`, `name` and
  `archivedAt`. The list takes a `transactionCategoryId` filter, which matches
  whether or not either category is archived. Item category names are unique
  per user, ignoring case and including archived item categories; a clashing
  name returns a `/problems/name-conflict` problem whose `existing` member
  names the item category that has it. An update archives the links it removes
  and restores them if a later update adds them back, and leaves links to
  archived transaction categories in place. Updating an archived item category
  returns `/problems/archived`. Archiving an item category also archives its
  active items and their active sizes, and unarchiving it restores the ones
  archived with it; archiving an archived item category, or unarchiving an
  active one, changes nothing, so either request is safe to repeat. Deleting
  an item category that an item uses, archived or not, returns
  `/problems/in-use/item`; deleting any other removes its links to transaction
  categories.
- Item endpoints under `/api/v1/items`: list, create, get, update (`PUT`),
  delete, archive and unarchive, each scoped to the current user, so another
  user's item returns 404. Create and update take `itemCategoryId`, `sizes`,
  at least one, and optional `tagIds`; neither list may repeat an entry. An
  unknown, another user's or archived item category, or an unknown or another
  user's tag, returns a `/problems/invalid-reference` problem with an `errors`
  entry pointing at each one. A size is a `value`, a positive string of at
  most 12 digits, 2 of them decimal places, and a `unit`: `g`, `kg`, `mL`,
  `L`, `each`, `unit` or `pack`. Values are matched as numbers and returned
  without trailing zeros, so `"500.00"` comes back as `"500"`. Responses carry
  the item category as `itemCategory`, the active sizes, or for an archived
  item the sizes archived with it, ordered by unit then value, and the tags as
  `{id, name}`, while list rows hold only `id`, `name`, `archivedAt` and
  `itemCategory`. The list sorts by `name` or `itemCategory` and takes
  `itemCategoryId`, `transactionCategoryId` and a repeatable `tagId` filter.
  Item names are unique per user, ignoring case and including archived items;
  a clashing name returns a `/problems/name-conflict` problem whose `existing`
  member names the item that has it and whose `itemCategory` member names that
  item's item category. An update replaces the item's tags, adds new sizes,
  unarchives a size that matches an archived one, and deletes a size it leaves
  out, or archives it if a transaction uses it. Updating an archived item
  returns `/problems/archived`. Archiving an item also archives its active
  sizes, and unarchiving it restores the ones archived with it; unarchiving an
  item whose item category is archived returns
  `/problems/parent-archived/item-category`, whose `itemCategory` member names
  that item category. Archiving an archived item, or unarchiving an active
  one, changes nothing, so either request is safe to repeat. Deleting an item
  that a transaction uses, through any of its sizes, returns
  `/problems/in-use/transaction`; deleting any other removes its sizes and
  tags.
- `GET /api/v1/items/{itemId}/sizes`, which lists the sizes of one of the
  current user's items, so another user's item returns 404. The sizes come
  with their `archivedAt` under `data`, not paged, ordered by unit then
  value, and the endpoint takes `archived` (`false`, `true` or `all`,
  default `false`).
- Paged lists: list endpoints take `page` and `pageSize` (1 to 200, default
  25) and return `data` with `page`, `pageSize`, `totalItems` and
  `totalPages`. Lookup lists also take `q` to search names, `sort` and
  `order`, and, for records that can be archived, `archived` (`false`,
  `true` or `all`, default `false`).
- An optional `Idempotency-Key` header on requests that create a record. A
  repeat with the same key and request within 24 hours returns the original
  response instead of creating a second record, and a repeat sent while the
  first is still running waits for it. The same key with a different request
  returns a `/problems/idempotency-key-mismatch` problem.
- Request bodies refuse fields they don't declare, at the top level or in a
  nested object, with a `/problems/validation` problem whose `errors` entries
  point at each such field. Query parameters an endpoint doesn't declare are
  still ignored.
- Problem types in the OpenAPI schema: each 409 and 422 response references
  the schema of every problem type the operation can return with that status,
  in a `oneOf` with a `discriminator` on `type` when there are several, and
  the response's description names them. Each problem type without extension
  members has one shared schema, such as `ValidationProblem`. `errors` is
  required on `ValidationProblem` and `InvalidReferenceProblem` and left out
  of the other problem type schemas, which never have it. The description of
  `type` says to handle a type the response doesn't list as a plain problem.
- Readable titles in the OpenAPI schema: property and parameter titles are
  their names as words, such as "Archived At" and "Page Size".
- An example path on the `Location` header of each 201 response in the
  OpenAPI schema, such as `/api/v1/payees/0192f0c4-5b6e-7c3a-9d2f-1a2b3c4d5e6f`,
  showing that it holds a path relative to the API's host.
- Patterns in the OpenAPI schema, so a client validating from `openapi.json`
  alone refuses what the server does: names refuse a value of only whitespace
  or one holding a NUL character, item size values refuse a value that isn't
  above 0 or has more than 12 digits or 2 decimal places, and `q` refuses a
  NUL character. Each pattern allows the surrounding whitespace the server
  trims.
- A description of the API and of each operation tag in the OpenAPI schema,
  so `/docs` and generated clients describe the API and each group of
  endpoints.

[Unreleased]: https://github.com/TheDarkArcher/budget-api/commits/main
