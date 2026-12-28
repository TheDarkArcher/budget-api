# Budget Tracker API — Design Document

| | |
|---|---|
| **Status** | Version 1 Design |
| **Last updated** | 2026-12-28 |

---

## 1. Overview

**Budget Tracker API** is a web backend API that gives you a clear picture of where your money goes. It records income and expenses, organises them into categories, and shows how spending changes over time.

No frontend for using the API is provided as part of this project.

---

## 2. Goals

### 2.1 Product
- **Store:** record and categorise transactions down to individual line items.
- **Display:** view and filter transactions, with totals.

### 2.2 Quality
- **Data integrity:** the database itself enforces correctness through types, constraints, foreign keys and triggers.
- **Well-defined API:** a consistent REST API documented with OpenAPI.
- **Reliable:** automated tests run in CI on every change.
- **Easy to run locally:** one command starts the stack (`docker compose up`); `uv run poe dev` runs the app outside Docker.
- **Deployable without rework:** moving to a server is a configuration and infrastructure task, never a code or structural change. See [Considerations for Deployment](#113-considerations-for-deployment).

### 2.3 Current Non-goals
- Alerts
- Multiple currencies
- Deployment to a server

---

## 3. Roadmap

### 3.1 Version 1 Roadmap

| Milestone | Focus | Scope |
|---|---|---|
| **Milestone 1** | Foundation | Transactions with line items; item list; transaction categories, item categories, payees and tags; filtering and totals; user system skeleton; database backups |
| **Milestone 2** | Reporting, analytics & budgets | Spending over time, category breakdowns, period comparisons, chart-ready aggregation; richer sorting and filtering, including record and impact counts on lookup lists, most-used ordering and a fuller transaction list; manual line ordering; budgets per category and period with actual spending against each budget |
| **Milestone 3** | User system | Registration, login, sessions or tokens, authorisation checks on every resource. Replaces the Milestone 1 stub |
| **Milestone 4** | CSV import & advanced analysis | CSV upload, column mapping, preview, duplicate detection; trends, forecasting, unusual-spending detection. Both share the same Python data libraries (pandas and similar) |

**User system skeleton (Milestone 1):** a `users` table exists and every user-owned table carries `user_id`. Every query is scoped to the current user, who is resolved by a single function. In Milestone 1 that function always returns one seeded dummy user; there is no login. In Milestone 3 that one function is replaced with real authentication and nothing else needs to change.

---

## 4. Domain Rules

Each rule ends with where it is enforced, using the layers in [Architecture](#5-architecture): the current-user resolver, HTTP handlers (including request validation), services, data access and the database. Where another layer checks a rule before the layer that enforces it, so the client gets a clear error, that layer is named under *Checked first in*. Guides that nothing enforces are in [Guidance](#48-guidance).

### 4.1 Transactions
- A transaction has a **date**, a **transaction category** and a **payee**, all required, and optional **notes**. There is no separate description field. *Enforced in: Database. Checked first in: HTTP handlers.*
- A transaction has at least one **line item**. *Enforced in: Services. Checked first in: HTTP handlers.*
- Whether a transaction is income or an expense comes from its **category**. *Enforced in: Database.*
- The **transaction total is the sum of its line totals**. It is never stored or entered directly. *Enforced in: Database.*
- Totals over a set of transactions give the **income total**, the **expense total** and the **net**, which is income minus expense. *Enforced in: Data access.*
- Transactions are listed newest first by date; transactions on the same date are listed most recently created first. *Enforced in: Data access.*
- A transaction can be deleted, and its lines are deleted with it. *Enforced in: Database.*
- Every line's item must belong to an **item category linked to the transaction's category**. *Enforced in: Services.*

### 4.2 Line Items
- A line has an **item size** (the item and the size bought), a **quantity** (decimal, e.g. `1.35` kg), a **line total** (the amount paid for that line), whether it was **discounted** (yes/no) and optional **notes**. *Enforced in: Database. Checked first in: HTTP handlers.*
- A line kept when its transaction is edited stays the same line, even if its values change. *Enforced in: Services.*
- Several lines of a transaction can use the same item size. *Enforced in: Database.*
- Quantity is always positive, and has at most 12 digits, 3 of them decimal places. *Enforced in: Database. Checked first in: HTTP handlers.*
- A line total is zero or more, so a free item can be recorded, and has at most 12 digits, 2 of them decimal places. *Enforced in: Database. Checked first in: HTTP handlers.*
- Lines are shown ordered case-insensitively by item category, then item name (default), or by item name, with ties kept in the order the lines were added, and lines added together in the order they were given; manual ordering is planned to be part of Milestone 2 as shown in the [Version 1 Roadmap](#31-version-1-roadmap). *Enforced in: Data access.*

### 4.3 Items
- An item is a reusable entry with a **name**, an **item category** and optional **tags** (many per item). Name uniqueness is defined in [Archiving and Deleting](#46-archiving-and-deleting). *Enforced in: Database. Checked first in: HTTP handlers.*
- An item has one or more **sizes**, so the same item can be bought in several sizes, and an active item always has at least one active size. *Enforced in: Services. Checked first in: HTTP handlers.*
- Each size is a separate entry with a positive number, of at most 12 digits, 2 of them decimal places, and a unit, for example `500 g` or `2 L`. *Enforced in: Database. Checked first in: HTTP handlers.*
- A size is identified by its value and unit, with values compared as numbers, so `500 g` and `500.0 g` are the same size. *Enforced in: Data access and Database. Checked first in: HTTP handlers.*
- Units are a fixed list, in this order: **g, kg, mL, L, each, unit, pack**. `unit` is for things that have no real size. *Enforced in: Database. Checked first in: HTTP handlers.*
- An item's sizes are listed by unit, in the order above, then by value. *Enforced in: Data access.*

### 4.4 Categories
- Transaction categories are user-editable and are either income or expense. *Enforced in: Database. Checked first in: HTTP handlers.*
- Whether a transaction category is income or expense can't be changed after it is created. *Enforced in: Database. Checked first in: HTTP handlers.*
- Item categories are a separate, user-editable list. *Enforced in: Database.*
- Item categories are **linked to transaction categories**, many-to-many: one item category can be linked to several transaction categories, and users can edit the links. *Enforced in: Database.*
- An item category is created and saved with at least one linked transaction category. It can be left with no active links when its linked transaction categories are archived, or with none when they are deleted. *Enforced in: Services. Checked first in: HTTP handlers.*
- A new user is given default categories and links: transaction categories **Salary** (income), **Groceries**, **Rent** and **Bills** (expense), and item categories **Food & Drink**, **Household**, **Personal Care** and **General / Other**, linked as below. *Enforced in: Services.*

  | Transaction category | Linked item categories |
  |---|---|
  | Salary | General / Other |
  | Groceries | Food & Drink, Household, Personal Care |
  | Rent | General / Other |
  | Bills | Household, General / Other |

- Changing links does not affect past transactions. When an edited transaction is saved, the [Transactions](#41-transactions) rule that every line's item category is linked to the transaction's category is checked again only for lines that are new or whose item size changed, or for every line if its transaction category changed. For that check, the links of an archived transaction category that the transaction already holds still count. *Enforced in: Services.*
- Archiving either category leaves the links between them in place. A link applies only while both of its categories are active, apart from the edited-transaction case above, so it comes back once both are unarchived, in either order. *Enforced in: Services and Data access.*

### 4.5 Payees and Tags
- Both are reusable lists per user. *Enforced in: Database.*

### 4.6 Archiving and Deleting
- Transaction categories, item categories, payees, items and item sizes can be **archived** and **unarchived**. Tags are deleted instead. *Enforced in: Services.*
- An archived record keeps the time it was archived, and unarchiving clears it. *Enforced in: Database.*
- Archived records are hidden from lists by default but still appear on past transactions. *Enforced in: Data access.*
- An archived record can't be newly used on a transaction. *Enforced in: Services.*
- A transaction that already uses an archived transaction category, payee or item size keeps it when edited; an archived item size stays only on a line that keeps it, and only while the transaction's category is unchanged. *Enforced in: Services.*
- Archived records can't be edited; they must be unarchived first. *Enforced in: Database. Checked first in: Services.*
- Links can't be added or removed while either of their categories is archived, except that deleting a category removes its links, as detailed below. *Enforced in: Database. Checked first in: Services.*
- Archiving cascades down from item categories to items to item sizes, and unarchiving restores what was archived with it. Records archived by a cascade get the same archive time as the record that started the cascade. *Enforced in: Services and Data access.*
- An item can't be created in or moved to an archived item category, and can't be unarchived while its item category is archived. *Enforced in: Services and Data access.*
- A size's value and unit never change; a different value or unit is a different size. *Enforced in: Database.*
- A size used by a transaction line is never deleted. *Enforced in: Database. Checked first in: Data access.*
- Removing a size deletes it, or archives it if a transaction line uses it; changing a size removes it and adds the new one; adding a size that matches an archived one unarchives it. *Enforced in: Data access.*
- A record that is still referenced **cannot be deleted**; it must be archived instead. A record is referenced when something else uses it (a transaction, a line or an item); links, including a tag's links to items, don't count. *Enforced in: Database.*
- An active transaction category can't be deleted while it is linked to an active item category. *Enforced in: Database. Checked first in: Services.*
- Apart from the rule above, links don't block a delete: deleting a transaction category, an item category or a tag removes its links. *Enforced in: Database.*
- Names of transaction categories, item categories, payees, items and tags are unique per user (ignoring case). Archived records are included, so you unarchive rather than create a duplicate. An item's sizes are unique within that item. *Enforced in: Database.*

### 4.7 Users (Skeleton)
- Each user only ever sees their own data. In Milestone 1 every request is scoped to the single dummy user. *Enforced in: Current-user resolver, Data access and Database.*

### 4.8 Guidance
- Income such as Salary is entered as a single line (for example item "Monthly salary" at size "1 unit").
- There is no default Refunds category. In Version 1 a refund is recorded as income under a category the user creates. Linking refunds to the original transaction is covered in [Future Ideas](#112-future-ideas).
- To delete a transaction category, first clear its links to each item category rather than archiving the transaction category to get past the check, since archiving is for hiding a category still needed for past records. The links can be cleared in three ways:
  - Edit the item category to drop the link
  - Archive the item category
  - Delete the item category, if nothing uses it

---

## 5. Architecture

```mermaid
flowchart LR
  B["External Frontend"] -- "REST / JSON" --> R
  subgraph API["Budget Tracker API"]
    R["Current-user resolver"] --> H["HTTP handlers"]
    H --> S["Services<br/>(business rules)"]
    S --> D["Data access<br/>(SQL)"]
  end
  D -- SQL --> P[("PostgreSQL 18")]
```

- **App:** a stateless FastAPI server.
  - **Handlers:** parse requests and shape responses.
  - **Services:** hold the business rules, as marked in [Domain Rules](#4-domain-rules).
  - **Data access:**
    - Runs hand-written SQL.
    - Services depend on data-access interfaces, not on the SQL implementations, and are given the implementations by their caller.
      - The API layer builds them in a FastAPI dependency for each request.
      - The current-user resolver and the seed script build their own.
      - No other application code uses the SQL implementations directly.
    - All the implementations used for one unit of work share a single connection, so the business rules in a service run in one database transaction.
    - A write the database refuses is translated into a domain error, such as a name conflict, from the constraint or trigger that refused it. A refusal it has no translation for is raised unchanged.
    - The database transaction stays usable after a translated refusal, so the service can still query the database, such as to look up the record behind a name conflict.
    - A request's database transaction commits when its endpoint returns, before the response starts, so a failed commit gives a 500 rather than a success, and a client can read a record as soon as the response that created it arrives.
  - **Domain:**
    - The records, list criteria and enums every layer may use, such as a transaction category and whether it's income or expense.
    - Request and response schemas never depend on data access.
  - **Current-user resolver:**
    - It runs in front of every request to a versioned API path (`/api/v1`, `/api/v2` and so on), first in the error order in [Errors](#89-errors).
    - In Milestone 1 it resolves every request to the seeded dummy user, the stub that Milestone 3's authentication replaces.
    - It looks the user up once per request, on a connection of its own, which it closes before the endpoint opens the request's connection, so a request holds only one database connection at a time. An endpoint that needs the current user is given the one it found.
    - The endpoints outside the versioned API paths, listed in [API Design](#8-api-design), don't need a current user.
- **Database:** the single source of truth; schema managed with versioned migrations.
- **Containers:** Docker Compose runs PostgreSQL and the backend, as described in [Local Development](#96-local-development).
- **CORS:**
  - Allowed origins come from `CORS_ALLOWED_ORIGINS`, a comma-separated list in which spaces around each origin are ignored.
  - Preflight requests are answered before the current-user resolver.
  - Preflight requests may ask for the methods the API uses (`GET`, `POST`, `PUT` and `DELETE`) and the request headers `Content-Type` and `Idempotency-Key`. Any other method or header is refused.
  - Every response, errors included, carries the CORS headers.
  - Responses expose the `Location` header, so a browser client on an allowed origin can read the path of a record it created ([Status Codes](#88-status-codes)).
- **Configuration:** environment variables, documented in a committed `.env.example`.
- **Logging:**
  - An unexpected error is logged with its traceback, while the client gets the 500 problem described in [Status Codes](#88-status-codes). This includes a readiness check that fails with an unexpected error.
  - A request made while the dummy user is missing logs a warning that the dummy user doesn't exist.

---

## 6. Technology Decisions

### 6.1 Backend Language: Python + FastAPI

| | Python + FastAPI | Go + chi + sqlc |
|---|---|---|
| Speed to Milestone 1 | Fast, little boilerplate | Slower, more hand-written code |
| OpenAPI | Generated from code, always in sync | Written by hand or spec-first |
| Validation | Pydantic | Hand-written or a library |
| Type safety | Type hints + mypy strict | Compiled, static |
| Dynamic queries (custom reports) | SQLAlchemy Core composes them safely | sqlc is static SQL only; needs a second tool |
| Data analysis | pandas, NumPy, statsmodels | Very limited |

**Decision:** Python + FastAPI.  
**Why:** analysis beyond plain aggregation (forecasting, trends, unusual-spending detection, statistics) is a core part of the product's future, and CSV import in Milestone 4 benefits from the same libraries. Python is far ahead here. Mypy in strict mode recovers much of the type safety Go would offer.

### 6.2 Database: PostgreSQL 18

| | PostgreSQL | SQLite |
|---|---|---|
| Setup | Needs a server (Docker) | None, a single file |
| Types | Strict; exact `NUMERIC`, real `DATE`/`TIMESTAMPTZ`, native enums | Loose by default; no exact decimal type, no date or enum types |
| Constraints | Foreign keys and CHECKs always enforced | Foreign keys off unless enabled on every connection |
| Reporting (Milestone 2) | `date_trunc`, window functions, CTEs, views | More limited |
| Concurrency (Milestone 3) | Many writers | One writer at a time |
| Deployment later | Matches hosted platforms | Likely needs migrating |

**Decision:** PostgreSQL 18.  
**Why:** strict types and enforced constraints, strong reporting features for Milestone 2, room for multiple users in Milestone 3, and built-in `uuidv7()`. Since Docker Compose is already part of the plan, the setup cost is mostly paid.

### 6.3 Data Access and Migrations
- **Data access:** SQLAlchemy Core + psycopg 3, with hand-written SQL and light tooling; **no ORM**.
- **Migrations:** Alembic.
- **Concurrency:** sync endpoints (plain `def`, never `async def`, so blocking database calls never run on the event loop) and a sync engine: simpler to write, debug and test, and plenty fast for this app.

### 6.4 Custom Reports (Future)
User-defined reports are built as **SQL aggregation in PostgreSQL**. A report definition is saved as JSON (dimensions, measures, filters, date grouping) and turned into a **parameterised query using allow-listed columns**; users never write SQL. Python data libraries are reserved for analysis SQL handles poorly, such as forecasting and statistics.

### 6.5 Tooling
- **Environments:** uv for Python versions, environments and the lockfile.
- **Validation:** Pydantic, with camelCase aliases on the wire.
- **Linting and types:** ruff for linting and formatting; mypy in strict mode.
- **OpenAPI linting:** vacuum, installed separately from uv and optional, lints `openapi.json` under the committed `.vacuum.yaml` ruleset. It isn't a quality gate: the [Document tests](#91-testing-pytest) enforce the [API Design](#8-api-design) conventions, and a lint result is a lead to judge against those conventions.
- **Tests:** pytest.
- **Project tasks:** Poe the Poet, outlined in [Tooling (Engineering Practice)](#92-tooling).
- **Continuous integration:** GitHub Actions runs the pipeline described in [Continuous Integration](#93-continuous-integration).

---

## 7. Data Model

```mermaid
erDiagram
  users ||--o{ transactions : owns
  users ||--o{ payees : owns
  payees ||--o{ transactions : "paid to / from"
  users ||--o{ transaction_categories : owns
  users ||--o{ item_categories : owns
  users ||--o{ items : owns
  users ||--o{ tags : owns
  transaction_categories ||--o{ transactions : classifies
  transactions ||--|{ transaction_lines : contains
  items ||--|{ item_sizes : "sized as"
  item_sizes ||--o{ transaction_lines : "bought as"
  item_categories ||--o{ transaction_category_item_categories : "allowed under"
  item_categories ||--o{ items : groups
  tags ||--o{ item_tags : applied
  items ||--o{ item_tags : tagged
  transaction_categories ||--o{ transaction_category_item_categories : allows
```

### 7.1 Constructs

| Construct | Name | Description |
|---|---|---|
| `Enum` | `category_type` | Whether a transaction category is `income` or `expense` |
| `Enum` | `size_unit` | The units an item size can use |
| `Table` | `users` | Owners of all user data. One seeded row in Milestone 1 |
| `Table` | `transaction_categories` | User's categories for transactions, each either income or expense |
| `Table` | `item_categories` | User's categories for items |
| `Table` | `transaction_category_item_categories` | Links transaction categories to the item categories allowed under them |
| `Table` | `payees` | User's list of who a transaction is paid to or received from |
| `Table` | `tags` | User's labels that can be applied to items |
| `Table` | `items` | User's entries for things that are bought, each in an item category, with one or more sizes |
| `Table` | `item_sizes` | The sizes an item can be bought in. Transaction lines point at a size |
| `Table` | `item_tags` | Links items to the tags applied to them |
| `Table` | `transactions` | A user's dated transaction with a category, a payee and optional notes. Its total comes from its lines |
| `Table` | `transaction_lines` | The lines of a transaction: an item size, quantity, line total, discount flag and optional notes |
| `Table` | `idempotency_keys` | Recent create requests sent with an `Idempotency-Key`, with the response each one received |
| `View` | `transaction_totals` | Each transaction with its total, the sum of its line totals, and its line count |
| `View` | `items_information` | Each item size with its item and item tags information |

### 7.2 Decisions
- **Keys:** every table has a single-column primary key `id` of type **`uuid`**, defaulting to **`uuidv7()`** (time-ordered, so indexes stay compact). Composite primary keys are not used; pairs that must be unique get a `UNIQUE` constraint.
- **Audit columns:** every table has `created_at` and `updated_at` (`TIMESTAMPTZ`). A `set_updated_at()` trigger on every table keeps `updated_at` current on each update, so no query can forget it.
- **Money:** stored as `NUMERIC(12,2)`, never a float. PostgreSQL's `MONEY` type was rejected: its formatting and precision depend on the database's `lc_monetary` setting, it stores no currency, and drivers return it as formatted strings. Multi-currency support would add a `currency_code CHAR(3)` column later.
- **Dates:** `DATE` for when a transaction happened; `TIMESTAMPTZ` for audit fields.
- **Deleting:** `RESTRICT` on anything still referenced (archive it instead); `CASCADE` for a transaction's lines, an item's sizes, tag links and both sides of a category link. A trigger refuses deleting an active transaction category while it is linked to an active item category, since its links would otherwise cascade away. Idempotency keys aren't owned data: they are removed with their user and never block deleting one.
- **Users:** can't be deleted while they own any data (`RESTRICT`). What account deletion should do is decided in Milestone 3.
- **Names:** all names are `NOT NULL` and can't be blank: `CHECK (btrim(name) != '')`.
- **Constraint names:** unique indexes and `CHECK` constraints are named explicitly (e.g. `payees_user_id_name_key`, `transaction_lines_quantity_positive`), so the API can map database errors to responses by name. A refused `RESTRICT` delete is reported by PostgreSQL as `restrict_violation` (SQLSTATE 23001), not `foreign_key_violation` (23503).
- **At least one line per transaction:** enforced in the service layer, inside one database transaction. A deferred trigger can be added later (see [Deferred Decisions](#111-deferred-decisions)).
- **Item-category link rule:** every line's item category must be linked to the transaction's category. This is enforced in the service layer, in the same database transaction as the at-least-one-line rule. When it is checked is defined in [Categories](#44-categories). A trigger can be added later (see [Deferred Decisions](#111-deferred-decisions)).
- **Archiving:** uses a nullable `archived_at` timestamp.
- **Lock order:**
  - A database transaction that locks more than one of these kinds of record locks them in this order:
    1. Transaction categories.
    2. Payees.
    3. Item categories.
    4. Items.
    5. Item sizes.
    6. Category links.
  - When two database transactions need conflicting locks on the same records, one waits for the other rather than the two deadlocking.
  - Kinds of record the database transaction doesn't need to lock are skipped, such as item categories when an item is deleted.
  - Records of one kind are locked in `id` order, unless a lock already held on their parent makes any other database transaction that locks several of them wait first, such as an item's sizes when the item is archived.
  - The order covers locks on existing records, including those that updates, deletes and triggers take. A record the database transaction has just created is left out, since no other database transaction can lock it yet.
  - The order is enforced in the services and data-access layers.
- **Category link history:**
  - An edit to an item category archives a link it removes, rather than deleting it, and unarchives the link if a later edit adds it back, so earlier links are kept.
  - Archiving and unarchiving links during an edit is enforced in the data-access layer.
  - Links are deleted only when one of their categories is deleted.
  - An archived link counts as removed: it no longer links its categories, so it doesn't block deleting a transaction category.
  - Archiving or unarchiving a link is refused while either of its categories is archived, as **Immutable records** describes.
  - The rules that category link history supports are in [Categories](#44-categories) and [Archiving and Deleting](#46-archiving-and-deleting).
- **Tag links:**
  - An edit to an item deletes the tag links it removes, rather than archiving them. Tags are lightweight additions to items and transactions don't rely on them, so removed tag links don't currently need to be kept.
  - Deleting tag links during an edit is enforced in the data-access layer.
- **Idempotency keys:** a stored response keeps its status and body together, never one without the other, so a replay never returns half a response.
- **Immutable user ownership:** user ids in user-owned tables are made immutable to ensure that the ownership of the data can not change.
- **Immutable records:** triggers refuse changing a transaction category's type, any change to an archived record other than unarchiving it, changing an item size's value or unit, moving an item size to another item, and adding or removing a link while either of its categories is archived, except when a category itself is deleted.
- **User matching:** composite foreign keys are used for direct links between user-owned tables, while transitive links are trigger-enforced with single-column foreign keys to check that the referenced row exists.

---

## 8. API Design

Except for the [Health](#84-health) endpoints and the [OpenAPI](#810-openapi) documents, all endpoints sit under **`/api/v1`** and are scoped to the current user.

### 8.1 Lookup Resources
`transaction-categories`, `item-categories`, `payees`, `tags`, `items`

| Method | Path | Notes | Problems |
|---|---|---|---|
| GET | `/{resource}` | Paged list | |
| POST | `/{resource}` | Create | `/problems/name-conflict`, `/problems/idempotency-key-mismatch` |
| GET | `/{resource}/{id}` | One record, archived or not | |
| PUT | `/{resource}/{id}` | Update the entire record, including the links it owns | `/problems/archived`, `/problems/name-conflict` |
| DELETE | `/{resource}/{id}` | Delete the record | `/problems/in-use/*` |
| POST | `/{resource}/{id}/archive` | Returns the record. Archiving an archived record changes nothing. Not for tags | |
| POST | `/{resource}/{id}/unarchive` | Returns the record. Unarchiving an active record changes nothing. Not for tags | `/problems/parent-archived/item-category` (items only) |

- **Problems column:** lists the problem types specific to each endpoint. It leaves out `/problems/validation`, which almost any request can raise, and `/problems/invalid-reference`, which any write with ids in its body can raise; both are in [Errors](#89-errors).
- **List parameters:**
  - `?q=` searches names, matching any name that contains it, ignoring case. It is trimmed, ignored when blank, at most 100 characters after trimming, and can't contain a NUL character.
  - `?archived=false|true|all`, default `false`.
  - `?sort=` and `?order=asc|desc`. Lists are ordered case-insensitively by name, ascending, by default, with ties broken by `id` in the same order.
- **Archive time:** every record except a tag has an `archivedAt` field, `null` while the record is active, holding its archive time as [Archiving and Deleting](#46-archiving-and-deleting) describes.
- **Transaction categories:**
  - `type` is set on create and isn't taken by a PUT.
  - Filter `?type=`.
- **Item categories:**
  - Take `transactionCategoryIds`, at least one.
  - Return the linked `transactionCategories` that are active, whether or not the item category itself is archived.
  - While none of its linked transaction categories are active, `transactionCategories` is empty and the item category can't be used on a transaction until one is unarchived or a PUT links another.
  - Links to archived transaction categories are never listed, can't be changed by a PUT and stay in place.
  - List rows hold only `id`, `name` and `archivedAt`. POST, PUT, archive and unarchive return the whole record, as `GET /item-categories/{itemCategoryId}` does.
  - Filter `?transactionCategoryId=`.
- **Items:**
  - Take `itemCategoryId`, optional `tagIds` (left out means none) and `sizes`, at least one.
  - Return active sizes only, or for an archived item the sizes archived with it.
  - List rows hold only `id`, `name`, `archivedAt` and `itemCategory` as a nested reference. POST, PUT, archive and unarchive return the whole record, as `GET /items/{itemId}` does.
  - Filters `?itemCategoryId=`, `?tagId=` and `?transactionCategoryId=`.
  - `?tagId=` is repeatable, matching an item that has any one of the tags given. An item must match every filter given.
  - `?sort=` accepts `name` or `itemCategory`, which orders case-insensitively by item category name, then item name. Every other lookup accepts only `name`.
- **Item sizes:**
  - Managed through `sizes` on `POST /items` and `PUT /items/{itemId}`, following the size rules in [Archiving and Deleting](#46-archiving-and-deleting).
  - Sizes are matched as [Items](#43-items) describes, so `"500"` and `"500.0"` are the same size.
  - `GET /items/{itemId}/sizes` lists an item's sizes with their `archivedAt` under `data`. It isn't paged and takes `?archived=false|true|all`, default `false`.
- **Tags:** deleted rather than archived. They take no `?archived=` and have no `archivedAt`.
- **Filtering by transaction category:** on item categories and items, `?transactionCategoryId=` matches through the item category's links, including links that don't apply while either category is archived.
- **Responses:**
  - Related records are nested as references: objects with `id`, `name` and `archivedAt`.
  - A reference identifies the related record, and its `archivedAt` lets a client show that the record is archived, such as the record behind a name conflict. Anything else about the record comes from that record's own endpoint.
  - Sizes carry their `id`, value, unit and `archivedAt`.
  - Tags carry only their `id` and `name`.
  - Nested lists, such as an item's tags, are ordered case-insensitively by name, then `id`.

### 8.2 Transactions

| Method | Path | Notes | Problems |
|---|---|---|---|
| GET | `/transactions` | Paged list | |
| POST | `/transactions` | Create the transaction and its lines in one database transaction | `/problems/item-category-not-linked`, `/problems/idempotency-key-mismatch` |
| GET | `/transactions/summary` | Totals for the transactions the filters match | |
| GET | `/transactions/{transactionId}` | The full transaction, including lines | |
| PUT | `/transactions/{transactionId}` | Update the entire transaction, including its lines | `/problems/item-category-not-linked` |
| DELETE | `/transactions/{transactionId}` | Delete the transaction and its lines | |

- **Problems column:** lists the problem types specific to each endpoint, as in [Lookup Resources](#81-lookup-resources).
- **Filters:** the list and the summary take `from` and `to` (inclusive, on `occurredOn`), `transactionCategoryId` and `type`.
- **List rows:** `id`, `occurredOn`, `type`, `total`, `lineCount`, and `transactionCategory` and `payee` as nested references.
- **Summary:** `incomeTotal`, `expenseTotal`, `net` and `transactionCount`, all zero when no transaction matches the filters.
- **Lines:**
  - Each line has an `id`, which stays the same across edits as [Line Items](#42-line-items) describes.
  - A PUT matches lines by `id`: a line with an `id` is updated, one without is added, and a saved line left out is deleted.
  - `GET /transactions/{transactionId}` orders lines by `?lineSort=itemCategory|item`, default `itemCategory`. POST and PUT return lines in the default order.
  - A line's `isDiscounted` is optional in a request, defaulting to `false`.
  - An `errors` entry points to a line by its position in the request body, such as `/lines/1/itemSizeId` or `/lines/1/id`.
  - A `/problems/item-category-not-linked` response has one `errors` entry per offending line, pointing at its `itemSizeId`.
- **Rules:**
  - The list order, the summary's totals and deleting follow [Transactions (Domain Rules)](#41-transactions).
  - `itemCategory` and `item` are the two line orders in [Line Items](#42-line-items).
  - Archived references follow [Archiving and Deleting](#46-archiving-and-deleting).
  - The link check on edits follows [Categories](#44-categories).

### 8.3 Other

| Method | Path | Notes |
|---|---|---|
| GET | `/me` | The current user (the Milestone 1 stub) |

### 8.4 Health
At the root, outside `/api/v1`, and designed for use by a load balancer or orchestrator:

| Method | Path | Notes |
|---|---|---|
| GET | `/health/live` | Checks if the process responds. Does not check any subsystems, so a database outage never restarts the app |
| GET | `/health/ready` | Checks the health of each subsystem. 200 when all pass, 503 when any fail. Both return the same health body, with any failing check marked, rather than a problem |

- **Readiness checks:**
  - Each check has a 2-second deadline, enforced by a `connect_timeout` on the connection and a `statement_timeout` on the check query.
  - The checks run concurrently.
  - A failing check is reported with its error and latency.
  - A check that runs out of time reports `Timed out` with its latency, or `Database unavailable` when the database's own timeouts end it first.
  - A check still running from an earlier request is the one exception: it isn't started again, and the new request reports it as `Timed out` with no latency.
  - A check that fails with an unexpected error, rather than reporting that its subsystem is unhealthy, returns the 500 problem from [Status Codes](#88-status-codes) instead of the health body.

### 8.5 Example: Create a Transaction

```json
POST /api/v1/transactions
{
  "occurredOn": "2026-10-23",
  "transactionCategoryId": "0192f0c4-…",
  "payeeId": "0192f0c4-…",
  "notes": null,
  "lines": [
    { "itemSizeId": "0192f0c4-…", "quantity": "2", "lineTotal": "3.50", "isDiscounted": true, "notes": null },
    { "itemSizeId": "0192f0c4-…", "quantity": "1.35", "lineTotal": "2.70", "isDiscounted": false, "notes": "loose" }
  ]
}
```

The 201 response holds the full transaction, as `GET /transactions/{transactionId}` returns it:

```json
{
  "id": "0192f0c4-…",
  "occurredOn": "2026-10-23",
  "type": "expense",
  "total": "6.20",
  "transactionCategory": { "id": "0192f0c4-…", "name": "Groceries", "archivedAt": null },
  "payee": { "id": "0192f0c4-…", "name": "Corner Store", "archivedAt": null },
  "notes": null,
  "lines": [
    {
      "id": "0192f0c4-…",
      "item": { "id": "0192f0c4-…", "name": "Apples", "archivedAt": null },
      "itemCategory": { "id": "0192f0c4-…", "name": "Food & Drink", "archivedAt": null },
      "itemSize": { "id": "0192f0c4-…", "value": "1", "unit": "kg", "archivedAt": null },
      "quantity": "1.35", "lineTotal": "2.70", "isDiscounted": false, "notes": "loose"
    },
    {
      "id": "0192f0c4-…",
      "item": { "id": "0192f0c4-…", "name": "Milk", "archivedAt": null },
      "itemCategory": { "id": "0192f0c4-…", "name": "Food & Drink", "archivedAt": null },
      "itemSize": { "id": "0192f0c4-…", "value": "2", "unit": "L", "archivedAt": null },
      "quantity": "2", "lineTotal": "3.50", "isDiscounted": true, "notes": null
    }
  ]
}
```

### 8.6 Paged List Response

```json
{ "data": [ … ], "page": 1, "pageSize": 25, "totalItems": 213, "totalPages": 5 }
```

### 8.7 Conventions
- **JSON:** camelCase on the wire and in query parameters; the Python code stays snake_case.
- **Path parameters:** camelCase, named as the singular of the resource whose record they identify plus `Id`, such as `payeeId` in `/payees/{payeeId}` and `itemCategoryId` in `/item-categories/{itemCategoryId}`.
- **Request bodies:** a body with a field the endpoint doesn't declare, at its top level or in an object nested in it, is refused, with an `errors` entry pointing at each such field.
- **Updates:** a PUT's body holds every editable field of the record, meaning every field its request schema declares. A field left out is set as it would be on create, or is refused if it's required. There is no PATCH.
- **Decimal numbers:**
  - Sent as JSON strings in requests and responses.
  - A request's string is trimmed of surrounding whitespace.
  - The string holds only digits and an optional decimal point with a digit on each side, such as `"3.5"` or `"500.0"`.
  - The value must be within the field's limits outlined in [Domain Rules](#4-domain-rules).
  - Responses always format money with 2 decimal places, such as `"3.50"`.
  - Responses drop trailing zeros from all other decimal numbers, such as `"1.35"` and `"500"`.
  - Responses drop leading zeros from every decimal number but keep the zero before a decimal point, so `"007"` is returned as `"7"` and `"0.5"` stays `"0.5"`.
- **Query parameters:**
  - An id must be well-formed.
  - A value must be within the parameter's allowed values or limits.
  - Only a parameter marked repeatable may be sent more than once.
  - A parameter the endpoint doesn't declare is ignored.
- **Filters:**
  - On any list or summary, an unknown, another user's or an archived id in a filter only narrows the result.
  - A `from` date after `to` matches no transactions.
- **Dates:** ISO-8601 (`2026-10-23`).
- **Names:** trimmed of surrounding whitespace, 1–100 characters long, and can't contain a NUL character.
- **Notes:** transaction and line notes are trimmed of surrounding whitespace, at most 1000 characters long, and can't contain a NUL character. A note that is empty after trimming is saved as `null`.
- **Paging:**
  - Paged endpoints accept `page` (default 1, at least 1) and `pageSize` (default 25, from 1 to 200).
  - A page past the end returns an empty `data` list.
  - `totalPages` is `totalItems` divided by `pageSize`, rounded up, so an empty result has `totalPages` 0.
  - Paging can't be turned off.
- **Idempotency:**
  - Every POST that creates a record accepts an optional `Idempotency-Key` header (1–255 characters), following the IETF Idempotency-Key draft.
  - A key is the header's text as sent, so any quotes are part of the key. The draft requires a quoted string, but many clients send keys without quotes, as other APIs accept, and plain text works for them and for clients that follow the draft.
  - The header may be sent only once.
  - A key is scoped to the user who sent it, or to requests with no user (such as registration in Milestone 3), and lasts 24 hours.
  - A repeat with the same key and request returns the original response and creates no second record.
  - Two requests are the same when they have the same method, the same path and the same body after validation, so key order, whitespace that is trimmed and fields sent with their default value make no difference.
  - A repeat sent while the first request is still running waits for it. The draft would return 409, but then the client would have to keep sending the request until the first one finished, where waiting gives it the result directly.
  - The same key with a different request is rejected with `/problems/idempotency-key-mismatch`.
  - Only successful creates are stored.

### 8.8 Status Codes

| Code | Used for |
|---|---|
| 200 | Successful read, update, archive or unarchive |
| 201 | Created, with a `Location` header holding the new record's path, such as `/api/v1/payees/{payeeId}` |
| 204 | Successful delete |
| 403 | No current user |
| 404 | Not found, **including another user's records** (never reveals they exist), or a malformed id in the path |
| 405 | A method the path doesn't support, with an `Allow` header listing the ones it does |
| 409 | Any 409 problem type in [Errors](#89-errors) |
| 422 | Any 422 problem type in [Errors](#89-errors) |
| 500 | An unexpected error, as a problem that gives no internal details |

### 8.9 Errors
- **Format:**
  - Errors use RFC 9457 `application/problem+json`, with the members `type`, `title`, `status` and `detail`.
  - The types that the Problem types table below marks "Always" in its `errors` column also have an `errors` array of field-level problems. No other problem has an `errors` member, `about:blank` included.
  - Each `errors` entry has a `detail` and either a `pointer`, a JSON Pointer into the body such as `/lines/1/itemSizeId`, or a `parameter`, naming a query or header parameter.
  - A problem or an `errors` entry may also carry extension members, each a [nested reference](#81-lookup-resources), as the Problem types table below lists.
  - A [readiness check](#84-health) that reports an unhealthy subsystem is the exception to this format: it returns the health body, not a problem.
- **Error order:** when a request has several problems, the first one found decides the response. They are checked in this order:
  1. The current user (403). This is checked before the request is routed or parsed, so without a current user every request to a [versioned API path](#5-architecture) returns 403, even one whose body isn't valid JSON or whose path or method is unknown.
  2. A malformed path id (404).
  3. Request validation, including the `Idempotency-Key` format (422).
  4. On a create sent with an `Idempotency-Key`, a stored response (replayed, or 422 on a mismatch).
  5. Finding the record (404).
  6. Editing an archived record, or unarchiving an item whose item category is archived (409).
  7. References (422).
  8. The item category link rule (422).
  9. Name and in-use conflicts (409).
- **Problem types:** when a status code has more than one meaning (409 and 422), `type` is one of the problem types below; otherwise it is `about:blank`.

  | Type | Status | `errors` | Extension members | Used for |
  |---|---|---|---|---|
  | `/problems/name-conflict` | 409 | Never | `existing`, the clashing record. For an item, also `itemCategory`, the clashing item's item category | A name that exists on another record, archived records included |
  | `/problems/archived` | 409 | Never | None | Editing an archived record |
  | `/problems/parent-archived/item-category` | 409 | Never | `itemCategory`, the archived item category | Unarchiving an item whose item category is archived |
  | `/problems/in-use/transaction` | 409 | Never | None | Deleting a transaction category, payee or item that a transaction uses, even when a transaction category is also linked to an active item category |
  | `/problems/in-use/item-category` | 409 | Never | None | Deleting an active transaction category linked to an active item category |
  | `/problems/in-use/item` | 409 | Never | None | Deleting an item category that items use, archived items included |
  | `/problems/validation` | 422 | Always | None | A request that is malformed or breaks a rule, including any rule in [Conventions](#87-conventions) without a type of its own, a repeated id or size in a lookup body, or a line `id` repeated in a PUT or sent on POST |
  | `/problems/invalid-reference` | 422 | Always | None | An unknown or archived id in a request body, including a line `id` that isn't one of the transaction's lines, or an archived item size kept on a line after the transaction category changes |
  | `/problems/item-category-not-linked` | 422 | Always | On each `errors` entry: `itemCategory`, the line's item category, and `transactionCategory`, the transaction's category | A transaction line whose item category isn't linked to the transaction category |
  | `/problems/idempotency-key-mismatch` | 422 | Never | None | An `Idempotency-Key` reused with a different request |


### 8.10 OpenAPI
- **Serving:** FastAPI serves `/openapi.json` and interactive docs at `/docs`.
- **Export:** an exported `openapi.json` is committed to this repo; CI fails if it no longer matches the code. The export gives the same text every time for the same code, so the file changes only when the API does.
- **Operation ids:**
  - Every operation has an explicit camelCase `operationId`.
  - An id is a verb plus the resource it acts on or what it returns, with the verb set by the method and path as in the table below, where `{resource}` is one of the resources in [Lookup Resources](#81-lookup-resources) or [Transactions (API Design)](#82-transactions), `{id}` is one of that resource's record ids, and `{subresource}` is a collection belonging to that record.
  - The resource is named in PascalCase from its path segment, such as `listItemCategories` and `createItemCategory` for `/item-categories`.
- **Summaries:**
  - Every operation has a short, sentence-case `summary` that reads as its `operationId` in words, such as "List payees".
  - A summary for a single record takes an article, such as "Create a payee" and "Get the current user".
- **Descriptions:** operation, response and field descriptions are written for clients, without docstring sections such as `Args:`. The `Idempotency-Key` description says how long a key lasts.
- **Titles:** property and parameter titles are their names as words in title case, such as "Archived At" and "Page Size", with a unit's abbreviation kept as it is written, such as "Latency ms". A name that isn't a word, such as `q`, has a title saying what it holds, such as "Search".
- **Info:** the document's `info` has a description of what the API does.
- **Operation tags:** each operation has one tag, naming the resource or group of endpoints it belongs to, such as `payees` or `health`. The document's top-level `tags` lists every tag an operation uses, each with a description, and no others.
- **Constraints:**
  - Each parameter's and request body field's schema carries the constraints it can express, such as lengths, ranges, allowed values and patterns.
  - A pattern allows the surrounding whitespace the server trims, and checks the value that is left. For example, a name needs at least one character that isn't whitespace and can't hold a NUL character, and a size value must be above 0 and within its limits.
  - Where a schema can't express a constraint exactly, such as a length counted after trimming, the schema may refuse a value the server accepts, but never accepts one that breaks the server's constraints on that value. The description of the field or parameter states the server's rule.
- **Created records:** the `Location` header on a 201 response has an example of the path it holds, such as `/api/v1/payees/0192f0c4-5b6e-7c3a-9d2f-1a2b3c4d5e6f`.
- **Problem schemas:**
  - Every named problem type in [Errors](#89-errors) has a schema in which `type` is a constant of that problem type.
  - A problem type's schema lists an `errors` member as required when the Problem types table in [Errors](#89-errors) marks that type "Always" in its `errors` column, and leaves the member out when the table marks it "Never". The plain problem schema, used for `about:blank` and for types a response doesn't list, has `errors` as an optional member, because an unlisted type may have one.
  - A problem type with extension members on the problem itself, such as `existing`, has a schema for each resource that returns it, in which those members are required.
  - A problem type whose `errors` entries carry extension members has its own `errors` entry schema, in which those members are required.
  - Each operation's response for a status references the schema of the one problem type the operation can return with that status. When the operation can return several problem types with that status, the response lists their schemas in a `oneOf` with a `discriminator` on `type`.
  - A 409 or 422 response's description names each problem type the operation can return with that status, such as `/problems/validation`.
  - Each problem schema's `type` description advises clients to handle a type the response doesn't list as a plain problem, from its `status`, `title` and `detail`.
  - 405 and 500 can come from any operation, so operations don't document them.
  - An operation whose only input is its path doesn't document a 422 response, since a malformed path id returns 404.
  - FastAPI's default validation schemas, `HTTPValidationError` and `ValidationError`, are left out, since a validation failure returns `/problems/validation`.

| Method and path | Operation id | Example |
|---|---|---|
| `GET /{resource}` | `list` plus the plural | `listPayees` |
| `POST /{resource}` | `create` plus the singular | `createPayee` |
| `GET`, `PUT` or `DELETE /{resource}/{id}` | `get`, `update` or `delete` respectively, plus the singular | `getPayee`, `updatePayee`, `deletePayee` |
| `POST /{resource}/{id}/archive` or `/unarchive` | `archive` or `unarchive` respectively, plus the singular | `archivePayee`, `unarchivePayee` |
| `GET /{resource}/{id}/{subresource}` | `list` plus the parent's singular plus the sub-resource's plural | `listItemSizes` |
| Any other `GET` path | `get` plus what it returns | `getCurrentUser`, `getLiveness`, `getReadiness`, `getTransactionSummary` |

---

## 9. Engineering Practice

### 9.1 Testing (pytest)
- **Service tests:** unit tests of the business rules in the service layer, with fake implementations of the data-access interfaces so no database is needed. The rules they cover are defined in [Domain Rules](#4-domain-rules) and [Decisions](#72-decisions).
- **API and integration tests:** run against a **real PostgreSQL 18** started by testcontainers, with Alembic migrations applied. API tests send requests through FastAPI's test client; integration tests call the part under test directly on the test's connection. Each test runs in an outer transaction that is rolled back. Service transactions run as savepoints inside it, so their commits are rolled back too.
- **Data-access tests:** cover the rules the data-access layer enforces, as marked in [Domain Rules](#4-domain-rules) and [Decisions](#72-decisions), and its own work, such as paging, sorting and translating refused writes into domain errors, against the same database in the rolled-back transaction.
- **Database-constraint tests:** cover the rules the database itself enforces, as listed in [Decisions](#72-decisions).
- **Concurrency tests:** unlike the tests above, a test of how concurrent database transactions interact commits its setup outside the rolled-back transaction, so the other connections can see it, and deletes what it committed when it finishes.
- **Script tests:** run the scripts against what they work on: scratch databases in the tests' PostgreSQL container, or a temporary git repository.
- **Document tests:** check the committed `openapi.json` against [API Design](#8-api-design) conventions, such as its operation ids, descriptions and declared responses, without starting the app.
- **Migration round-trip test:** an upgrade to head, a downgrade to base, then another upgrade.
- **Regression tests:** every bug fix comes with a test that fails before the fix and passes after it, so the bug can't come back, even when this document doesn't state the behaviour. The test is the kind above that covers the layer where the bug was, marked with `@pytest.mark.regression` and a one-line comment describing the bug, with its issue number if there is one, so `pytest -m regression` finds them all.

### 9.2 Tooling
- **Poe tasks:** run with `uv run poe <task>`, defined in `pyproject.toml`:
  - `check`: runs every quality gate (lint, then test).
  - `lint`: checks linting, formatting and types with ruff and mypy.
  - `format`: fixes auto-fixable lint issues, then formats the code.
  - `test`: runs pytest with coverage. Extra arguments go to pytest.
  - `migrate`: runs Alembic, by default `upgrade head`.
  - `dev`: runs the API locally with auto-reload, outside Docker.
  - `build-label`: prints the build label for the current commit.
  - `seed`: seeds the dummy user's data.
  - `export-openapi`: exports `openapi.json`.
  - `backup`: dumps the database to a timestamped file.
  - `restore`: loads a chosen dump back into the database.

### 9.3 Continuous Integration
- **Backend pipeline:** ruff → mypy → pytest → Docker image build → image smoke test.
- **Image smoke test:** the built image is started against PostgreSQL, the migrations run as a one-off step, and `/health/ready` must return 200, so local-only assumptions are caught before they reach a deployment.
- **OpenAPI drift check:** carried out as part of the pytest test suite.
- **Coverage:** pytest-cov reports it and never fails the build. CI raises a `::warning::` annotation when coverage is below **70%**.
- **Pre-commit hooks:** none; checks run in CI only.

### 9.4 Git Workflow
- **Branching:**
  - GitLab Flow with environment branches (`main` → `staging` → `production`).
  - Short-lived feature branches are merged to `main` through pull requests.
  - `staging` holds what is being verified for release; `production` holds what is released.
  - Changes only move downstream. Nothing is committed directly to `staging` or `production`.
- **Promotion:** the next branch is fast-forwarded to the commit being promoted (`git push origin main:staging`, then `git push origin staging:production`). Force-pushes are blocked, so only fast-forwards are possible and `production` always contains exactly the commits verified on `staging`. GitHub pull requests can't fast-forward, so promotion is a push, not a PR.
- **Fixes go upstream first:** a fix is merged to `main` and promoted like any other change, then released as a patch. There are no hotfix branches; if `main` holds unreleased work that must not ship yet, it is finished or reverted before the fix is promoted. This decision may be reviewed and changed if that proves impractical.

### 9.5 Versioning
- **Releases:** a [Semantic Versioning](https://semver.org) version (`MAJOR.MINOR.PATCH`).
  - MAJOR for changes that break existing API clients.
  - MINOR for backwards-compatible features.
  - PATCH for backwards-compatible fixes.
- **Before 1.0:**
  - `0.x` versions are pre-release, and the API is not considered stable until `1.0.0`; any `0.x` release may break it.
  - Each finished roadmap milestone is a minor release (Milestone 1 → `0.1.0`, Milestone 2 → `0.2.0`, …), and fixes between milestones are patch releases (e.g. `0.2.1`).
  - `1.0.0` is the Version 1 release, made up of the roadmap milestones. It is released once those milestones are complete and the API is declared stable.
- **API URL version:** the `/api/vN` prefix matches the release's MAJOR version, so it changes only with a major release. Releases before `1.0.0` use `/api/v1`.
- **Old API versions:** after a new major version is released, old versions keep being served.
- **Deprecation process:**
  - An old API version endpoint may be marked as deprecated.
  - Once marked, the endpoint's responses carry a `Deprecation` header ([RFC 9745](https://www.rfc-editor.org/rfc/rfc9745)).
  - Once a removal date is set, the endpoint's responses also carry a `Sunset` header with that date ([RFC 8594](https://www.rfc-editor.org/rfc/rfc8594)).
- **Single source:** the version is set only in `pyproject.toml`. The app, `/health` endpoints and `openapi.json` read it from there.
- **Build labels:** a label identifies every build, using semver pre-release and build-metadata suffixes:

  | Build | Label | Example |
  |---|---|---|
  | Any commit on `main` | `X.Y.Z-dev.N+SHA`, where N is the number of commits since the last release tag | `0.2.0-dev.47+1a2b3c4` |
  | Promoted to `staging` | `X.Y.Z-rc.N`, from tag `vX.Y.Z-rc.N` | `0.2.0-rc.1` |
  | Promoted to `production` | `X.Y.Z`, from tag `vX.Y.Z` | `0.2.0` |

  - N counts from the last release tag (`vX.Y.Z` or `vX.Y.Z-rc.N`), or from the first commit if there is none.
  - The image is built once per commit and promoted by adding tags, never rebuilt, so production runs the image that was verified on staging.
  - The dev label is computed at build time from `git describe` and the version in the working tree's `pyproject.toml` (`uv run poe build-label`), and passed into the image as the `APP_BUILD` build argument.
  - A build from a working tree with uncommitted or untracked changes adds `.dirty` to the dev label, such as `0.2.0-dev.47+1a2b3c4.dirty`.
  - `/health` endpoints report the build label as `build` alongside `version`, and leave `build` out when no label is set.
  - Docker image tags can't contain `+`, so image tags use `_` in its place (e.g. `budget-api:0.2.0-dev.47_1a2b3c4`).
  - The committed `openapi.json` keeps the plain version so the drift check doesn't change on every commit, while the schema a running app serves at `/openapi.json` reports the build label as its version, or the plain version when no label is set.
- **Release process:**
  1. A `Release X.Y.Z` pull request on `main` sets the version in `pyproject.toml`, re-exports `openapi.json` and moves the changelog's `Unreleased` section under the new version and date.
  2. `main` is promoted to `staging` and the commit is tagged `vX.Y.Z-rc.N`. A fix found on staging goes to `main` and is promoted again as the next release candidate.
  3. Once verified, `staging` is promoted to `production` and the same commit is tagged `vX.Y.Z`.
  4. A follow-up pull request moves `main` to the next minor version, so later dev builds sort after the release.
- **Tags:** annotated tags named `vX.Y.Z` or `vX.Y.Z-rc.N`, never moved or deleted.
- **Changelog:** `CHANGELOG.md` follows [Keep a Changelog](https://keepachangelog.com). Each pull request adds its user-visible changes under `Unreleased`; breaking changes go under their own **Breaking** heading.

### 9.6 Local Development
- **Docker Compose:** `docker compose up` starts **postgres:18** (data in a named volume) and the **backend with auto-reload**.
- **Configuration:** `.env` values, as described in [Architecture](#5-architecture).
- **Migrations:** a command runs them.
- **Seeding:**
  - `provision_user()` creates a user's default transaction categories, item categories and the links between them. The Milestone 1 seed script calls it for the dummy user; Milestone 3 registration reuses it.
  - Seeding again once the dummy user exists changes nothing.
  - The seed script exits with 0 when it creates the dummy user or finds that it already exists, and with 1 when seeding fails.

### 9.7 Backups
- **Backup:**
  - `uv run poe backup` runs `pg_dump -Fc` and writes `backups/db_backup_<timestamp>.dump`, creating the `backups/` folder if it's missing. The timestamp uses the ISO 8601 basic format (`yyyymmddTHHMMSS`).
  - The `backups/` folder is git-ignored.
  - A dump is readable only by its owner, and a backup never overwrites an existing dump.
  - A backup that fails or is interrupted leaves no file.
- **Restore:**
  - `uv run poe restore <file>` loads the named dump into the database.
  - A missing database is created for the restore, and nothing is left behind if the restore fails or is interrupted.
  - A file that can't be opened, or isn't a dump, is refused without changing anything.
  - It refuses to overwrite an existing database that isn't empty unless `-f` or `--force` is given.
  - A database counts as empty when it has no schemas besides `public` and PostgreSQL's built-in ones, nothing in `public` (such as a table, view, sequence, type or function) and no large objects.
  - A database whose emptiness can't be checked counts as not empty, and a warning is logged.
  - An existing database that isn't empty is set aside while restoring and put back if the restore fails; an empty one is dropped, and recreated empty if the restore fails.
  - A set-aside copy is named `<name>_before_restore_<timestamp>`, with the timestamp in the same format as a dump's.
  - If dropping an empty database fails, the restore stops without changing anything.
  - An interrupted restore is undone the same way as a failed one.
  - If putting the original database back fails, the error names the database that holds it. If recreating an empty database fails, the error says no data was lost.
  - If dropping the set-aside copy fails after a successful restore, the restore still succeeds, leaves the copy in place and logs a warning.
  - A set-aside copy left by an earlier restore doesn't block a later restore and is left unchanged.
  - A database whose set-aside name would be too long for PostgreSQL is refused, unless it is empty and so is dropped rather than set aside.
- **Stopping the app:** required before a restore; a restore refuses while anything is connected to the database.
- **Exit codes:**
  - `backup` and `restore` exit with 0 on success and 1 on failure.
  - An interrupted command exits with 130 and logs a one-line message instead of a traceback. An interrupted restore's message says where to find the original data.
- **Documentation:** the README documents both and recommends backing up regularly.

---

## 10. Risks

| Risk | Mitigation |
|---|---|
| The item list fills with near-duplicates ("Milk 2L" vs "Milk 2 L") | Case-insensitive unique item names, sizes held under one item, search, archiving; merging items as a future option. Unique names don't catch spelling variants such as "Milk 2 L" |
| Triggers add behaviour that is hidden from the application code | Database-constraint tests |
| Losing data | Backup and restore scripts, documented in the README |
| Dependency on PostgreSQL 18 for `uuidv7()` | Compose image pinned to `postgres:18` |
| Local-only shortcuts creep in and block deployment | Deployment-readiness rules in [Considerations for Deployment](#113-considerations-for-deployment), an environment-neutral `compose.yaml`, the CI image smoke test |
| The triggers for transitive tables linking two user-owned tables are not re-checked when the owning row changes or is inserted later in the same transaction | The user id in user-owned tables are immutable preventing them from changing after the trigger has verified them |
| User accounts need to be merged | Drop user id immutability and replace the triggers for transitive tables linking two user-owned tables with composite foreign keys |

---

## 11. Future

### 11.1 Deferred Decisions

| Question | When it matters |
|---|---|
| Authentication approach: cookie sessions or tokens, password hashing, replacing the dummy-user stub | Milestone 3 |
| Whether CSV imports and heavy analysis run inside the request or as background jobs | Milestone 4 |
| Deployment target and pipeline behind the `staging` and `production` branches | Later |
| Enforcing these rules, which services or data access enforce today, with database triggers as well: at least one line per transaction, the item-category link rule ([Transactions](#41-transactions)), an active item keeping an active size ([Items](#43-items)), an item category being saved with a link ([Categories](#44-categories)), an archived record not being newly used on a transaction, and an item not being created in or moved to an archived item category, or unarchived while its item category is archived ([Archiving and Deleting](#46-archiving-and-deleting)) | Any time |
| Concurrency control for PUT, such as an ETag from `updated_at` checked with `If-Match`, so two clients can't overwrite each other's changes | When more than one client edits the same records |
| How expired idempotency keys are removed: by storage with a TTL or a scheduled job outside the app, instead of the app deleting them on each create sent with a key | When deleting them on each create slows creates down |

### 11.2 Future Ideas
- Refunds linked to the original transaction.
- Merging near-duplicate items.
- User-defined custom reports.
- Recording the amount saved on discounted items.
- Multiple currencies (`currency_code`).
- Grouping payees into income and expense.
- Alerts: notifications when spending nears or goes over a budget.

### 11.3 Considerations for Deployment
- **One image, every environment:** environments differ only in environment variables and Compose overlays; the app has no dev-only code paths.
- **Config from the environment only:** secrets are never in the image or the repo, `.env` is a local convenience, and missing or invalid settings stop the app at startup.
- **Stateless process:** no state outside the database, no writes to local disk, and logs go to stdout.
- **Runs behind a reverse proxy:** the proxy terminates TLS; the app trusts forwarded headers only from configured proxy addresses.
- **Migrations are a separate one-off step:** run from the same image, never on app startup, and each one stays compatible with the previous release's code (expand, then contract).
- **Database is just a `DATABASE_URL`:** the same code works with a Postgres container or a managed service; TLS options go in the URL.
- **Health checks and graceful shutdown:** liveness and readiness follow orchestrator conventions ([Health](#84-health)), and in-flight requests finish on SIGTERM.
- **Compose layering:** `compose.yaml` is environment-neutral (no published ports, bind mounts or reload), `compose.override.yaml` adds dev conveniences, and a future production overlay adds only the image reference, proxy and restart policies.
