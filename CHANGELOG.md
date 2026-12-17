# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
Breaking changes are listed under their own **Breaking** heading.

## [Unreleased]

### Added

- Payee endpoints under `/api/v1/payees` to list, create, get, update,
  delete, archive and unarchive payees.
- Tag endpoints under `/api/v1/tags` to list, create, get, update and delete
  tags. Tags are deleted rather than archived, and deleting a tag removes it
  from the items it's on.
- Transaction category endpoints under `/api/v1/transaction-categories` to
  list, create, get, update, delete, archive and unarchive categories. Each
  category is `income` or `expense`, set when it's created.
- Item category endpoints under `/api/v1/item-categories` to list, create,
  get, update, delete, archive and unarchive item categories, each linked to
  one or more transaction categories. Archiving an item category also
  archives its items, and unarchiving it restores the items archived with it.
- Item endpoints under `/api/v1/items` to list, create, get, update, delete,
  archive and unarchive items, each with an item category, one or more sizes
  (such as `500 g` or `2 each`) and optional tags.
- `GET /api/v1/items/{itemId}/sizes` to list an item's sizes, including
  archived ones on request.
- `GET /api/v1/me` to get the current user's id and name. Until user
  management exists, every request acts as a single dummy user, created by
  seeding the database.
- Default transaction categories (Salary, Groceries, Rent and Bills) and item
  categories (Food & Drink, Household, Personal Care and General / Other) for
  every new user.
- Paged list endpoints, with `page` and `pageSize` parameters, name search
  with `q`, sorting with `sort` and `order`, and an `archived` filter for
  records that can be archived, plus filters on some lists, such as `type`
  for transaction categories and `tagId` for items.
- Records scoped to the current user, so another user's record, or a
  malformed id in the path, returns 404.
- Archiving for payees, categories and items: an archived record can't be
  updated until it's unarchived, and archiving or unarchiving twice changes
  nothing.
- Names unique per user, ignoring case, for payees, tags, categories and
  items. A clashing name returns a problem that identifies the record
  already using it.
- An optional `Idempotency-Key` header on create requests, so a request
  retried within 24 hours returns the original response instead of creating
  a second record.
- Error responses as RFC 9457 problem details (`application/problem+json`),
  with a named `type` such as `/problems/name-conflict` for each 409 and 422
  problem, so clients can tell them apart; validation problems point at each
  field at fault, and unexpected errors return a 500 with no internal detail.
- Validation that refuses request body fields an endpoint doesn't declare and
  query parameters sent more than once, unless they take a list of values.
- Health checks at `GET /health/live` and `GET /health/ready`, reporting the
  version and build.
- Interactive API documentation at `/docs` and the OpenAPI schema at
  `/openapi.json`, also committed to the repository as `openapi.json` so
  clients can generate their API types without running the API.
- A client-friendly OpenAPI schema: named operations (such as
  `getCurrentUser`), summaries and descriptions, a description of the API and
  of each group of endpoints, a schema for each problem type an operation can
  return, readable titles, example `Location` paths, and patterns that match
  the server's own validation.
- Cross-origin requests from the origins listed in `CORS_ALLOWED_ORIGINS`,
  so a browser frontend on another origin can call the API.
- Docker Compose setup with PostgreSQL 18 and a `migrate` service that
  upgrades the database and seeds the dummy user, or `uv run poe seed` to
  seed it outside Docker.
- Configuration from environment variables, documented in `.env.example`.
- `uv run poe backup` to dump the database to a timestamped file in
  `backups/`, and `uv run poe restore <file>` to restore a dump. Dumps are
  readable only by their owner, a restore refuses while anything is
  connected, and restoring over a database that holds data requires
  `--force`.

[Unreleased]: https://github.com/TheDarkArcher/budget-api/commits/main
