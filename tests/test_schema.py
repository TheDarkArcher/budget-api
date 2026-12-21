"""Tests for the database schema: constraints, cascades, the view and triggers.

Every test runs inside the per-test transaction from conftest.py, so nothing
it writes outlives the test. Statements expected to fail run inside a
savepoint, so the failure doesn't abort the rest of the test.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from psycopg import errors
from records import (
    World,
    add_item,
    add_item_category,
    add_line,
    add_size,
    add_tag,
    add_transaction,
    add_transaction_category,
    add_user,
    link_categories,
    make_world,
    tag_item,
)
from sql import (
    bound_tstring,
    count,
    one,
    one_row,
    ordered_rows,
    run,
    transaction_time,
    wait_until_blocked,
)
from sqlalchemy import Connection, Engine, TString, tstring
from sqlalchemy.exc import DBAPIError

from app.domain.items import SizeUnit

# ============================
# |   Helpers and fixtures   |
# ============================


# Statements for each archivable record, keyed by what they do; "record" is
# the World attribute holding its id. An item size has no column that may
# change, so its edit changes the value, which the archived check must refuse
# before the size check does.
ARCHIVABLE_RECORDS = [
    pytest.param(
        {
            "record": "transaction_category",
            "archive": "UPDATE transaction_categories SET archived_at = now()"
            " WHERE id = :id",
            "unarchive": "UPDATE transaction_categories SET archived_at = NULL"
            " WHERE id = :id",
            "edit": "UPDATE transaction_categories SET name = 'Rent' WHERE id = :id",
            "unarchive_and_edit": "UPDATE transaction_categories"
            " SET archived_at = NULL, name = 'Rent' WHERE id = :id",
        },
        id="transaction category",
    ),
    pytest.param(
        {
            "record": "item_category",
            "archive": "UPDATE item_categories SET archived_at = now() WHERE id = :id",
            "unarchive": "UPDATE item_categories SET archived_at = NULL WHERE id = :id",
            "edit": "UPDATE item_categories SET name = 'Household' WHERE id = :id",
            "unarchive_and_edit": "UPDATE item_categories"
            " SET archived_at = NULL, name = 'Household' WHERE id = :id",
        },
        id="item category",
    ),
    pytest.param(
        {
            "record": "payee",
            "archive": "UPDATE payees SET archived_at = now() WHERE id = :id",
            "unarchive": "UPDATE payees SET archived_at = NULL WHERE id = :id",
            "edit": "UPDATE payees SET name = 'Corner Store' WHERE id = :id",
            "unarchive_and_edit": "UPDATE payees"
            " SET archived_at = NULL, name = 'Corner Store' WHERE id = :id",
        },
        id="payee",
    ),
    pytest.param(
        {
            "record": "item",
            "archive": "UPDATE items SET archived_at = now() WHERE id = :id",
            "unarchive": "UPDATE items SET archived_at = NULL WHERE id = :id",
            "edit": "UPDATE items SET name = 'Juice' WHERE id = :id",
            "unarchive_and_edit": "UPDATE items"
            " SET archived_at = NULL, name = 'Juice' WHERE id = :id",
        },
        id="item",
    ),
    pytest.param(
        {
            "record": "item_size",
            "archive": "UPDATE item_sizes SET archived_at = now() WHERE id = :id",
            "unarchive": "UPDATE item_sizes SET archived_at = NULL WHERE id = :id",
            "edit": "UPDATE item_sizes SET size_value = 3 WHERE id = :id",
            "unarchive_and_edit": "UPDATE item_sizes"
            " SET archived_at = NULL, size_value = 3 WHERE id = :id",
        },
        id="item size",
    ),
]

# Archiving either side of Alice's link, and changing that link.
ARCHIVE_TRANSACTION_CATEGORY = (
    "UPDATE transaction_categories SET archived_at = now()"
    " WHERE id = :transaction_category"
)
ARCHIVE_ITEM_CATEGORY = (
    "UPDATE item_categories SET archived_at = now() WHERE id = :item_category"
)
ARCHIVE_LINKED_CATEGORY = [
    pytest.param(ARCHIVE_TRANSACTION_CATEGORY, id="transaction category archived"),
    pytest.param(ARCHIVE_ITEM_CATEGORY, id="item category archived"),
]
# Archiving one side of Alice's link, named by its key in add_unlinked_categories.
ARCHIVED_SIDE = [
    pytest.param(
        ARCHIVE_TRANSACTION_CATEGORY,
        "transaction_category",
        id="transaction category archived",
    ),
    pytest.param(ARCHIVE_ITEM_CATEGORY, "item_category", id="item category archived"),
]
INSERT_CATEGORY_LINK = (
    "INSERT INTO transaction_category_item_categories"
    " (transaction_category_id, item_category_id)"
    " VALUES (:transaction_category, :item_category)"
)
ARCHIVE_CATEGORY_LINK = (
    "UPDATE transaction_category_item_categories SET archived_at = now()"
    " WHERE transaction_category_id = :transaction_category"
    " AND item_category_id = :item_category"
)
UNARCHIVE_CATEGORY_LINK = (
    "UPDATE transaction_category_item_categories SET archived_at = NULL"
    " WHERE transaction_category_id = :transaction_category"
    " AND item_category_id = :item_category"
)
CHANGE_CATEGORY_LINK = [
    pytest.param(ARCHIVE_CATEGORY_LINK, id="update"),
    pytest.param(
        "DELETE FROM transaction_category_item_categories"
        " WHERE transaction_category_id = :transaction_category"
        " AND item_category_id = :item_category",
        id="delete",
    ),
]


def fails(
    connection: Connection,
    error: type[Exception],
    sql: TString,
    *,
    constraint: str | None = None,
) -> None:
    with pytest.raises(DBAPIError) as caught, connection.begin_nested():
        connection.execute(sql)
    assert isinstance(caught.value.orig, error), caught.value.orig
    if constraint is not None:
        assert isinstance(caught.value.orig, errors.Error)
        assert caught.value.orig.diag.constraint_name == constraint


def add_world_transaction(connection: Connection, world: World, *totals: str) -> UUID:
    transaction = add_transaction(
        connection, world.user, world.transaction_category, world.payee
    )
    for total in totals:
        add_line(connection, transaction, world.item_size, total)
    return transaction


def category_link_ids(world: World) -> dict[str, UUID]:
    """Return the ids of a world's category link, keyed by their SQL parameters."""
    return {
        "transaction_category": world.transaction_category,
        "item_category": world.item_category,
    }


def add_unlinked_categories(connection: Connection, user: UUID) -> dict[str, UUID]:
    return {
        "transaction_category": add_transaction_category(connection, user, "Rent"),
        "item_category": add_item_category(connection, user, "Household"),
    }


def item_category_links_count(connection: Connection, item_category: UUID) -> int:
    return count(
        connection,
        tstring(t"""
            SELECT count(*)
            FROM transaction_category_item_categories
            WHERE item_category_id = {item_category}
        """),
    )


def transaction_category_links_count(connection: Connection, category: UUID) -> int:
    return count(
        connection,
        tstring(t"""
            SELECT count(*)
            FROM transaction_category_item_categories
            WHERE transaction_category_id = {category}
        """),
    )


def add_category_link(
    engine: Engine, transaction_category: UUID, item_category: UUID
) -> None:
    with engine.begin() as connection:
        run(
            connection,
            bound_tstring(
                INSERT_CATEGORY_LINK,
                transaction_category=transaction_category,
                item_category=item_category,
            ),
        )


def delete_transaction_category(engine: Engine, category: UUID) -> None:
    with engine.begin() as connection:
        # One line, so wait_until_blocked's LIKE matches its start.
        run(
            connection,
            tstring(t"DELETE FROM transaction_categories WHERE id = {category}"),
        )


@pytest.fixture
def bob(connection: Connection) -> World:
    return make_world(connection, "Bob")


# =========================
# |   Keys and defaults   |
# =========================


def test_ids_default_to_uuid_v7(connection: Connection, alice: World) -> None:
    """DESIGN.md Decisions: every table has a uuid primary key id, defaulting to
    uuidv7().
    """
    user = one_row(connection, tstring(t"SELECT id FROM users WHERE id = {alice.user}"))
    assert user.id.version == 7


# =====================
# |   User matching   |
# =====================


# Composite foreign keys for direct links between user-owned tables,
# triggers for transitive links. Never reference another user's data.


# Each case names the World attributes it binds from Alice as :<name> and
# from Bob as :other_<name>.
@pytest.mark.parametrize(
    ("sql", "own", "other"),
    [
        pytest.param(
            "INSERT INTO transaction_category_item_categories"
            " (transaction_category_id, item_category_id)"
            " VALUES (:transaction_category, :other_item_category)",
            ("transaction_category",),
            ("item_category",),
            id="category link to other user's item category",
        ),
        pytest.param(
            "INSERT INTO transaction_category_item_categories"
            " (transaction_category_id, item_category_id)"
            " VALUES (:other_transaction_category, :item_category)",
            ("item_category",),
            ("transaction_category",),
            id="category link to other user's transaction category",
        ),
        pytest.param(
            "INSERT INTO items (user_id, name, item_category_id)"
            " VALUES (:user, 'Bread', :other_item_category)",
            (),
            ("item_category",),
            id="item in other user's item category",
        ),
        pytest.param(
            "INSERT INTO item_tags (item_id, tag_id) VALUES (:item, :other_tag)",
            ("item",),
            ("tag",),
            id="item tagged with other user's tag",
        ),
        pytest.param(
            "INSERT INTO item_tags (item_id, tag_id) VALUES (:other_item, :tag)",
            ("tag",),
            ("item",),
            id="other user's item tagged",
        ),
        pytest.param(
            "INSERT INTO transactions"
            " (user_id, occurred_on, transaction_category_id, payee_id)"
            " VALUES (:user, '2026-10-23', :transaction_category, :other_payee)",
            ("transaction_category",),
            ("payee",),
            id="transaction with other user's payee",
        ),
        pytest.param(
            "INSERT INTO transactions"
            " (user_id, occurred_on, transaction_category_id, payee_id)"
            " VALUES (:user, '2026-10-23', :other_transaction_category, :payee)",
            ("payee",),
            ("transaction_category",),
            id="transaction in other user's category",
        ),
    ],
)
def test_rejects_references_to_another_users_data(
    connection: Connection,
    alice: World,
    bob: World,
    sql: str,
    own: tuple[str, ...],
    other: tuple[str, ...],
) -> None:
    """DESIGN.md Decisions: composite foreign keys and triggers check that linked
    user-owned rows belong to the same user.
    """
    params = {name: getattr(alice, name) for name in own} | {
        f"other_{name}": getattr(bob, name) for name in other
    }
    fails(
        connection,
        errors.ForeignKeyViolation,
        bound_tstring(sql, user=alice.user, **params),
    )


def test_rejects_line_for_another_users_item(
    connection: Connection, alice: World, bob: World
) -> None:
    """DESIGN.md Decisions: transitive links between user-owned tables are
    trigger-enforced to belong to the same user.
    """
    transaction = add_world_transaction(connection, alice, "1.00")
    fails(
        connection,
        errors.ForeignKeyViolation,
        tstring(t"""
            INSERT INTO transaction_lines (
                transaction_id,
                item_size_id,
                quantity,
                line_total
            )
            VALUES ({transaction}, {bob.item_size}, 1, 1)
        """),
    )


def test_rejects_line_in_another_users_transaction(
    connection: Connection, alice: World, bob: World
) -> None:
    """DESIGN.md Decisions: transitive links between user-owned tables are
    trigger-enforced to belong to the same user.
    """
    transaction = add_world_transaction(connection, bob, "1.00")
    fails(
        connection,
        errors.ForeignKeyViolation,
        tstring(t"""
            INSERT INTO transaction_lines (
                transaction_id,
                item_size_id,
                quantity,
                line_total
            )
            VALUES ({transaction}, {alice.item_size}, 1, 1)
        """),
    )


def test_rejects_changing_a_reference_to_another_users_data(
    connection: Connection, alice: World, bob: World
) -> None:
    """DESIGN.md Decisions: composite foreign keys and triggers check that linked
    user-owned rows belong to the same user.
    """
    transaction = add_world_transaction(connection, alice, "1.00")
    fails(
        connection,
        errors.ForeignKeyViolation,
        tstring(t"""
            UPDATE transactions
            SET payee_id = {bob.payee}
            WHERE id = {transaction}
        """),
    )
    fails(
        connection,
        errors.ForeignKeyViolation,
        tstring(t"""
            UPDATE transaction_lines
            SET item_size_id = {bob.item_size}
            WHERE transaction_id = {transaction}
        """),
    )


def test_rejects_references_to_missing_rows(
    connection: Connection, alice: World
) -> None:
    """DESIGN.md Decisions: transitive links use single-column foreign keys to check
    that the referenced row exists.
    """
    fails(
        connection,
        errors.ForeignKeyViolation,
        tstring(t"""
            INSERT INTO items (user_id, name, item_category_id)
            VALUES ({alice.user}, 'Bread', {uuid4()})
        """),
    )


@pytest.mark.parametrize(
    "name",
    [
        "items_user_id_item_category_id_fkey",
        "transactions_user_id_transaction_category_id_fkey",
        "transactions_user_id_payee_id_fkey",
    ],
)
def test_direct_links_use_composite_foreign_keys(
    connection: Connection, name: str
) -> None:
    """DESIGN.md Decisions: composite foreign keys are used for direct links between
    user-owned tables.
    """
    columns = one(
        connection,
        tstring(t"""
            SELECT cardinality(conkey)
            FROM pg_constraint
            WHERE contype = 'f'
                AND conname = {name}
        """),
    )
    assert columns == 2


# ================================
# |   Immutable user ownership   |
# ================================


@pytest.mark.parametrize(
    ("sql", "attribute"),
    [
        pytest.param(
            "UPDATE transaction_categories SET user_id = :user WHERE id = :id",
            "transaction_category",
            id="transaction category",
        ),
        pytest.param(
            "UPDATE item_categories SET user_id = :user WHERE id = :id",
            "item_category",
            id="item category",
        ),
        pytest.param(
            "UPDATE payees SET user_id = :user WHERE id = :id", "payee", id="payee"
        ),
        pytest.param("UPDATE tags SET user_id = :user WHERE id = :id", "tag", id="tag"),
        pytest.param(
            "UPDATE items SET user_id = :user WHERE id = :id", "item", id="item"
        ),
        pytest.param(
            "UPDATE transactions SET user_id = :user WHERE id = :id",
            "transaction",
            id="transaction",
        ),
    ],
)
def test_user_ids_cannot_change(
    connection: Connection, alice: World, bob: World, sql: str, attribute: str
) -> None:
    """DESIGN.md Decisions: user ids in user-owned tables are immutable."""
    ids = vars(alice) | {
        "transaction": add_world_transaction(connection, alice, "1.00")
    }
    fails(
        connection,
        errors.IntegrityConstraintViolation,
        bound_tstring(sql, user=bob.user, id=ids[attribute]),
    )


def test_setting_user_id_to_its_current_value_is_allowed(
    connection: Connection, alice: World
) -> None:
    """DESIGN.md Decisions: user ids in user-owned tables are immutable, so ownership
    can't change.
    """
    run(
        connection,
        tstring(t"UPDATE payees SET user_id = {alice.user} WHERE id = {alice.payee}"),
    )


# =========================
# |   CHECK constraints   |
# =========================


@pytest.mark.parametrize("quantity", ["0", "-1"])
def test_rejects_non_positive_quantities(
    connection: Connection, alice: World, quantity: str
) -> None:
    """DESIGN.md Line Items: quantity is always positive."""
    transaction = add_world_transaction(connection, alice, "1.00")
    fails(
        connection,
        errors.CheckViolation,
        tstring(t"""
            INSERT INTO transaction_lines (
                transaction_id,
                item_size_id,
                quantity,
                line_total
            )
            VALUES ({transaction}, {alice.item_size}, {Decimal(quantity)}, 1.00)
        """),
        constraint="transaction_lines_quantity_positive",
    )


def test_rejects_negative_line_totals(connection: Connection, alice: World) -> None:
    """DESIGN.md Line Items: a line total is zero or more."""
    transaction = add_world_transaction(connection, alice, "1.00")
    fails(
        connection,
        errors.CheckViolation,
        tstring(t"""
            INSERT INTO transaction_lines (
                transaction_id,
                item_size_id,
                quantity,
                line_total
            )
            VALUES ({transaction}, {alice.item_size}, 1, -0.01)
        """),
        constraint="transaction_lines_line_total_non_negative",
    )


def test_zero_line_total_is_allowed(connection: Connection, alice: World) -> None:
    """DESIGN.md Line Items: a line total is zero or more, so a free item can be
    recorded.
    """
    add_world_transaction(connection, alice, "0")


@pytest.mark.parametrize("size", ["0", "-2"])
def test_rejects_non_positive_item_sizes(
    connection: Connection, alice: World, size: str
) -> None:
    """DESIGN.md Items: each size is a positive number."""
    fails(
        connection,
        errors.CheckViolation,
        tstring(t"""
            INSERT INTO item_sizes (item_id, size_value, size_unit)
            VALUES ({alice.item}, {Decimal(size)}, 'each')
        """),
    )


@pytest.mark.parametrize(
    "sql",
    [
        pytest.param("INSERT INTO users (name) VALUES (:name)", id="user"),
        pytest.param(
            "INSERT INTO transaction_categories (user_id, name, type)"
            " VALUES (:user, :name, 'expense')",
            id="transaction category",
        ),
        pytest.param(
            "INSERT INTO item_categories (user_id, name) VALUES (:user, :name)",
            id="item category",
        ),
        pytest.param(
            "INSERT INTO payees (user_id, name) VALUES (:user, :name)", id="payee"
        ),
        pytest.param(
            "INSERT INTO tags (user_id, name) VALUES (:user, :name)", id="tag"
        ),
        pytest.param(
            "INSERT INTO items (user_id, name, item_category_id)"
            " VALUES (:user, :name, :item_category)",
            id="item",
        ),
    ],
)
@pytest.mark.parametrize(
    "name", [pytest.param("", id="empty"), pytest.param("   ", id="spaces")]
)
def test_rejects_blank_names(
    connection: Connection, alice: World, sql: str, name: str
) -> None:
    """DESIGN.md Decisions: all names are NOT NULL and can't be blank."""
    fails(
        connection,
        errors.CheckViolation,
        bound_tstring(sql, name=name, **vars(alice)),
    )


def test_item_sizes_keep_fractional_values(
    connection: Connection, alice: World
) -> None:
    """DESIGN.md Items: a size has at most 12 digits, 2 of them decimal places."""
    size = one(
        connection,
        tstring(t"""
            INSERT INTO item_sizes (item_id, size_value, size_unit)
            VALUES ({alice.item}, 1.5, 'L')
            RETURNING size_value
        """),
    )
    assert size == Decimal("1.5")


@pytest.mark.parametrize("unit", ["g", "kg", "mL", "L", "each", "unit", "pack"])
def test_size_units_accept_the_fixed_list(
    connection: Connection, alice: World, unit: str
) -> None:
    """DESIGN.md Items: units are a fixed list: g, kg, mL, L, each, unit, pack."""
    run(
        connection,
        tstring(t"""
            INSERT INTO item_sizes (item_id, size_value, size_unit)
            VALUES ({alice.item}, 1, {SizeUnit(unit)})
        """),
    )


@pytest.mark.parametrize("unit", ["l", "ml"])
def test_size_units_are_a_fixed_case_sensitive_list(
    connection: Connection, alice: World, unit: str
) -> None:
    """DESIGN.md Items: units are a fixed list: g, kg, mL, L, each, unit, pack."""
    # A SizeUnit can't hold a unit outside the list, so PostgreSQL casts it.
    fails(
        connection,
        errors.InvalidTextRepresentation,
        tstring(t"""
            INSERT INTO item_sizes (item_id, size_value, size_unit)
            VALUES ({alice.item}, 1, {unit}::size_unit)
        """),
    )


# ===================================
# |   Case-insensitive uniqueness   |
# ===================================


@pytest.mark.parametrize(
    "sql",
    [
        pytest.param(
            "INSERT INTO transaction_categories (user_id, name, type)"
            " VALUES (:user, 'GROCERIES', 'expense')",
            id="transaction category",
        ),
        pytest.param(
            "INSERT INTO item_categories (user_id, name)"
            " VALUES (:user, 'food & drink')",
            id="item category",
        ),
        pytest.param(
            "INSERT INTO payees (user_id, name) VALUES (:user, 'SUPERMARKET')",
            id="payee",
        ),
        pytest.param(
            "INSERT INTO tags (user_id, name) VALUES (:user, 'dairy')", id="tag"
        ),
        pytest.param(
            "INSERT INTO items (user_id, name, item_category_id)"
            " VALUES (:user, 'MILK', :item_category)",
            id="item",
        ),
    ],
)
def test_names_are_unique_per_user_ignoring_case(
    connection: Connection, alice: World, bob: World, sql: str
) -> None:
    """DESIGN.md Archiving and Deleting: names are unique per user, ignoring case."""
    # Bob already has these names, so they only need to be unique per user.
    fails(
        connection,
        errors.UniqueViolation,
        bound_tstring(sql, user=alice.user, item_category=alice.item_category),
    )


def test_archived_names_still_count_as_taken(
    connection: Connection, alice: World
) -> None:
    """DESIGN.md Archiving and Deleting: name uniqueness includes archived records."""
    run(
        connection,
        tstring(t"UPDATE payees SET archived_at = now() WHERE id = {alice.payee}"),
    )
    fails(
        connection,
        errors.UniqueViolation,
        tstring(
            t"INSERT INTO payees (user_id, name) VALUES ({alice.user}, 'supermarket')"
        ),
    )


def test_item_sizes_are_unique_within_an_item(
    connection: Connection, alice: World
) -> None:
    """DESIGN.md Archiving and Deleting: an item's sizes are unique within that item."""

    def insert(item: UUID, size: Decimal, unit: SizeUnit) -> TString:
        return tstring(t"""
            INSERT INTO item_sizes (item_id, size_value, size_unit)
            VALUES ({item}, {size}, {unit})
        """)

    other_item = add_item(connection, alice.user, alice.item_category, "Juice")
    run(connection, insert(alice.item, Decimal(1), SizeUnit.L))
    run(connection, insert(alice.item, Decimal(2), SizeUnit.KG))
    run(connection, insert(other_item, Decimal(2), SizeUnit.L))
    fails(
        connection,
        errors.UniqueViolation,
        insert(alice.item, Decimal("2.000"), SizeUnit.L),
    )


# ==============================
# |   Cascades and restricts   |
# ==============================


# A refused ON DELETE RESTRICT is reported as RestrictViolation (23001),
# not ForeignKeyViolation (23503).


def test_deleting_a_transaction_deletes_its_lines(
    connection: Connection, alice: World
) -> None:
    """DESIGN.md Transactions (Domain Rules): a transaction can be deleted, and its
    lines are deleted with it.
    """
    transaction = add_world_transaction(connection, alice, "1.00", "2.00")
    run(connection, tstring(t"DELETE FROM transactions WHERE id = {transaction}"))
    lines = count(
        connection,
        tstring(t"""
            SELECT count(*)
            FROM transaction_lines
            WHERE transaction_id = {transaction}
        """),
    )
    assert lines == 0


def test_deleting_a_tag_removes_it_from_items(
    connection: Connection, alice: World
) -> None:
    """DESIGN.md Archiving and Deleting: deleting a tag removes its links."""
    run(connection, tstring(t"DELETE FROM tags WHERE id = {alice.tag}"))
    links = count(
        connection,
        tstring(t"SELECT count(*) FROM item_tags WHERE item_id = {alice.item}"),
    )
    assert links == 0


def test_deleting_an_item_removes_its_tags(
    connection: Connection, alice: World
) -> None:
    """DESIGN.md Decisions: deleting cascades to tag links."""
    run(connection, tstring(t"DELETE FROM items WHERE id = {alice.item}"))
    links = count(
        connection,
        tstring(t"SELECT count(*) FROM item_tags WHERE tag_id = {alice.tag}"),
    )
    assert links == 0


def test_deleting_an_item_removes_its_sizes(
    connection: Connection, alice: World
) -> None:
    """DESIGN.md Decisions: deleting cascades to an item's sizes."""
    run(connection, tstring(t"DELETE FROM items WHERE id = {alice.item}"))
    sizes = count(
        connection,
        tstring(t"SELECT count(*) FROM item_sizes WHERE item_id = {alice.item}"),
    )
    assert sizes == 0


def test_deleting_an_item_category_removes_its_links(
    connection: Connection, alice: World
) -> None:
    """DESIGN.md Archiving and Deleting: deleting an item category removes its links."""
    # A new item category, since one with items can't be deleted.
    item_category = add_item_category(connection, alice.user, "Household")
    link_categories(connection, alice.transaction_category, item_category)
    run(connection, tstring(t"DELETE FROM item_categories WHERE id = {item_category}"))
    links = item_category_links_count(connection, item_category)
    assert links == 0


@pytest.mark.parametrize(
    ("sql", "attribute"),
    [
        pytest.param("DELETE FROM payees WHERE id = :id", "payee", id="payee"),
        pytest.param(
            "DELETE FROM transaction_categories WHERE id = :id",
            "transaction_category",
            id="category",
        ),
        pytest.param("DELETE FROM items WHERE id = :id", "item", id="item"),
        pytest.param(
            "DELETE FROM item_sizes WHERE id = :id", "item_size", id="item size"
        ),
    ],
)
def test_cannot_delete_records_still_used_by_a_transaction(
    connection: Connection, alice: World, sql: str, attribute: str
) -> None:
    """DESIGN.md Archiving and Deleting: a record that is still referenced cannot be
    deleted.
    """
    add_world_transaction(connection, alice, "1.00")
    fails(
        connection,
        errors.RestrictViolation,
        bound_tstring(sql, id=getattr(alice, attribute)),
    )


def test_cannot_delete_an_item_category_that_has_items(
    connection: Connection, alice: World
) -> None:
    """DESIGN.md Archiving and Deleting: a record that is still referenced, such as by
    an item, cannot be deleted.
    """
    fails(
        connection,
        errors.RestrictViolation,
        tstring(t"DELETE FROM item_categories WHERE id = {alice.item_category}"),
    )


def test_cannot_delete_a_user_who_owns_data(
    connection: Connection, alice: World
) -> None:
    """DESIGN.md Decisions: users can't be deleted while they own any data."""
    fails(
        connection,
        errors.RestrictViolation,
        tstring(t"DELETE FROM users WHERE id = {alice.user}"),
    )


# =========================
# |   Immutable records   |
# =========================


@pytest.mark.parametrize("statements", ARCHIVABLE_RECORDS)
@pytest.mark.parametrize("change", ["edit", "archive", "unarchive_and_edit"])
def test_archived_records_can_only_be_unarchived(
    connection: Connection, alice: World, statements: dict[str, Any], change: str
) -> None:
    """DESIGN.md Archiving and Deleting: archived records can't be edited; they must be
    unarchived first.
    """
    record = getattr(alice, statements["record"])
    run(connection, bound_tstring(statements["archive"], id=record))
    fails(
        connection,
        errors.IntegrityConstraintViolation,
        bound_tstring(statements[change], id=record),
        constraint="archived_record_immutable",
    )


@pytest.mark.parametrize("statements", ARCHIVABLE_RECORDS)
def test_archived_records_can_be_unarchived(
    connection: Connection, alice: World, statements: dict[str, Any]
) -> None:
    """DESIGN.md Decisions: triggers refuse any change to an archived record other than
    unarchiving it.
    """
    record = getattr(alice, statements["record"])
    run(connection, bound_tstring(statements["archive"], id=record))
    run(connection, bound_tstring(statements["unarchive"], id=record))


def test_transaction_category_type_cannot_change(
    connection: Connection, alice: World
) -> None:
    """DESIGN.md Categories: whether a transaction category is income or expense can't
    be changed.
    """
    fails(
        connection,
        errors.IntegrityConstraintViolation,
        tstring(t"""
            UPDATE transaction_categories
            SET type = 'income'
            WHERE id = {alice.transaction_category}
        """),
        constraint="transaction_categories_type_immutable",
    )


@pytest.mark.parametrize(
    "sql",
    [
        pytest.param("UPDATE item_sizes SET size_value = 3 WHERE id = :id", id="value"),
        pytest.param(
            "UPDATE item_sizes SET size_unit = 'kg' WHERE id = :id", id="unit"
        ),
    ],
)
def test_item_size_value_and_unit_cannot_change(
    connection: Connection, alice: World, sql: str
) -> None:
    """DESIGN.md Archiving and Deleting: a size's value and unit never change."""
    # Alice's size is unused, so the refusal doesn't depend on transaction lines.
    fails(
        connection,
        errors.IntegrityConstraintViolation,
        bound_tstring(sql, id=alice.item_size),
        constraint="item_sizes_size_immutable",
    )


def test_item_size_cannot_move_to_another_item(
    connection: Connection, alice: World
) -> None:
    """DESIGN.md Decisions: triggers refuse moving an item size to another item."""
    other_item = add_item(connection, alice.user, alice.item_category, "Juice")
    fails(
        connection,
        errors.IntegrityConstraintViolation,
        tstring(t"""
            UPDATE item_sizes
            SET item_id = {other_item}
            WHERE id = {alice.item_size}
        """),
        constraint="item_sizes_item_id_immutable",
    )


# ======================
# |   Category links   |
# ======================


# A link can't change while either of its categories is archived, unless
# the change is a category's delete removing it.


@pytest.mark.parametrize("archive", ARCHIVE_LINKED_CATEGORY)
@pytest.mark.parametrize("change", CHANGE_CATEGORY_LINK)
def test_links_cannot_change_while_a_category_is_archived(
    connection: Connection, alice: World, archive: str, change: str
) -> None:
    """DESIGN.md Archiving and Deleting: links can't be added or removed while either of
    their categories is archived.
    """
    ids = category_link_ids(alice)
    run(connection, bound_tstring(archive, **ids))
    fails(
        connection,
        errors.IntegrityConstraintViolation,
        bound_tstring(change, **ids),
        constraint="transaction_category_item_categories_category_archived",
    )


@pytest.mark.parametrize("archive", ARCHIVE_LINKED_CATEGORY)
def test_links_cannot_be_unarchived_while_a_category_is_archived(
    connection: Connection, alice: World, archive: str
) -> None:
    """DESIGN.md Decisions: archiving or unarchiving a link is refused while either of
    its categories is archived.
    """
    # The link is archived while both categories are active, then one of them
    # is archived.
    ids = category_link_ids(alice)
    run(connection, bound_tstring(ARCHIVE_CATEGORY_LINK, **ids))
    run(connection, bound_tstring(archive, **ids))
    fails(
        connection,
        errors.IntegrityConstraintViolation,
        bound_tstring(UNARCHIVE_CATEGORY_LINK, **ids),
        constraint="transaction_category_item_categories_category_archived",
    )


@pytest.mark.parametrize(("archive", "archived_side"), ARCHIVED_SIDE)
def test_links_cannot_be_added_while_a_category_is_archived(
    connection: Connection, alice: World, archive: str, archived_side: str
) -> None:
    """DESIGN.md Archiving and Deleting: links can't be added while either of their
    categories is archived.
    """
    # The new link joins the archived one of Alice's categories to a new
    # active category on the other side.
    ids = category_link_ids(alice)
    run(connection, bound_tstring(archive, **ids))
    new_ids = add_unlinked_categories(connection, alice.user)
    fails(
        connection,
        errors.IntegrityConstraintViolation,
        bound_tstring(
            INSERT_CATEGORY_LINK, **new_ids | {archived_side: ids[archived_side]}
        ),
        constraint="transaction_category_item_categories_category_archived",
    )


@pytest.mark.parametrize(("archive", "archived_side"), ARCHIVED_SIDE)
def test_adding_a_link_during_a_concurrent_archive_is_refused(
    engine: Engine, carol: World, archive: str, archived_side: str
) -> None:
    """DESIGN.md Archiving and Deleting: links can't be added while either of their
    categories is archived.
    """
    # The link's insert starts while the archive isn't committed yet, so it
    # must wait and then see the category as archived, rather than link it.
    with engine.begin() as setup:
        new_ids = add_unlinked_categories(setup, carol.user)
    ids = category_link_ids(carol)
    link_ids = new_ids | {archived_side: ids[archived_side]}
    # The executor comes first so that, on a failure, the connections close
    # and release the archive's lock before the executor waits for the link.
    with (
        ThreadPoolExecutor(max_workers=1) as executor,
        engine.connect() as archiver,
        engine.connect() as watcher,
    ):
        run(archiver, bound_tstring(archive, **ids))
        linking = executor.submit(
            add_category_link,
            engine,
            link_ids["transaction_category"],
            link_ids["item_category"],
        )
        wait_until_blocked(watcher, "INSERT INTO transaction_category_item_%")
        archiver.commit()
        with pytest.raises(DBAPIError) as caught:
            linking.result(timeout=10)
    assert isinstance(caught.value.orig, errors.IntegrityConstraintViolation)
    assert (
        caught.value.orig.diag.constraint_name
        == "transaction_category_item_categories_category_archived"
    )


def test_deleting_a_category_waits_for_a_concurrent_link(
    engine: Engine, carol: World
) -> None:
    """DESIGN.md Archiving and Deleting: an active transaction category can't be deleted
    while it is linked to an active item category.
    """
    # The delete starts while a link to the category isn't committed yet, so it
    # must wait and then see the link, rather than cascade it away.
    with engine.begin() as setup:
        transaction_category = add_transaction_category(setup, carol.user, "Rent")
    # The executor comes first so that, on a failure, the connections close
    # and release the link's lock before the executor waits for the delete.
    with (
        ThreadPoolExecutor(max_workers=1) as executor,
        engine.connect() as linker,
        engine.connect() as watcher,
    ):
        run(
            linker,
            bound_tstring(
                INSERT_CATEGORY_LINK,
                transaction_category=transaction_category,
                item_category=carol.item_category,
            ),
        )
        deleting = executor.submit(
            delete_transaction_category, engine, transaction_category
        )
        wait_until_blocked(watcher, "DELETE FROM transaction_categories%")
        linker.commit()
        with pytest.raises(DBAPIError) as caught:
            deleting.result(timeout=10)
    assert isinstance(caught.value.orig, errors.RestrictViolation)
    assert (
        caught.value.orig.diag.constraint_name
        == "transaction_categories_item_category_link"
    )


def test_deleting_an_archived_transaction_category_removes_its_links(
    connection: Connection, alice: World
) -> None:
    """DESIGN.md Archiving and Deleting: deleting a category removes its links, even
    while it is archived.
    """
    run(
        connection,
        bound_tstring(
            ARCHIVE_TRANSACTION_CATEGORY,
            transaction_category=alice.transaction_category,
        ),
    )
    run(
        connection,
        tstring(t"""
            DELETE FROM transaction_categories
            WHERE id = {alice.transaction_category}
        """),
    )
    links = item_category_links_count(connection, alice.item_category)
    assert links == 0


def test_deleting_an_item_category_removes_links_to_archived_categories(
    connection: Connection, alice: World
) -> None:
    """DESIGN.md Archiving and Deleting: deleting a category removes its links, even to
    an archived category.
    """
    item_category = add_item_category(connection, alice.user, "Household")
    link_categories(connection, alice.transaction_category, item_category)
    run(
        connection,
        bound_tstring(
            ARCHIVE_TRANSACTION_CATEGORY,
            transaction_category=alice.transaction_category,
        ),
    )
    run(connection, tstring(t"DELETE FROM item_categories WHERE id = {item_category}"))
    links = item_category_links_count(connection, item_category)
    assert links == 0


def test_cannot_delete_an_active_transaction_category_with_an_active_link(
    connection: Connection, alice: World
) -> None:
    """DESIGN.md Archiving and Deleting: an active transaction category can't be deleted
    while it is linked to an active item category.
    """
    fails(
        connection,
        errors.RestrictViolation,
        tstring(t"""
            DELETE FROM transaction_categories
            WHERE id = {alice.transaction_category}
        """),
        constraint="transaction_categories_item_category_link",
    )


@pytest.mark.parametrize(
    "unlink",
    [
        pytest.param(
            "UPDATE transaction_category_item_categories SET archived_at = now()"
            " WHERE transaction_category_id = :transaction_category",
            id="link archived",
        ),
        pytest.param(ARCHIVE_ITEM_CATEGORY, id="item category archived"),
    ],
)
def test_a_transaction_category_without_an_applying_link_deletes_with_its_links(
    connection: Connection, alice: World, unlink: str
) -> None:
    """DESIGN.md Archiving and Deleting: deleting a transaction category, an item
    category or a tag removes its links.
    """
    run(
        connection,
        bound_tstring(
            unlink,
            transaction_category=alice.transaction_category,
            item_category=alice.item_category,
        ),
    )
    run(
        connection,
        tstring(t"""
            DELETE FROM transaction_categories
            WHERE id = {alice.transaction_category}
        """),
    )
    links = transaction_category_links_count(connection, alice.transaction_category)
    assert links == 0


# ========================
# |   Idempotency keys   |
# ========================


def test_idempotency_keys_are_unique_per_user(
    connection: Connection, alice: World, bob: World
) -> None:
    """DESIGN.md Conventions: an idempotency key is scoped to the user who sent it."""
    insert = (
        "INSERT INTO idempotency_keys (user_id, key, request_hash)"
        " VALUES (:user, 'abc', 'hash')"
    )
    run(connection, bound_tstring(insert, user=alice.user))
    run(connection, bound_tstring(insert, user=bob.user))
    fails(
        connection,
        errors.UniqueViolation,
        bound_tstring(insert, user=alice.user),
        constraint="idempotency_keys_user_id_key_key",
    )


def test_idempotency_keys_without_a_user_are_unique(connection: Connection) -> None:
    """DESIGN.md Conventions: an idempotency key is scoped to the user who sent it, or
    to requests with no user.
    """
    insert = tstring(t"""
        INSERT INTO idempotency_keys (user_id, key, request_hash)
        VALUES (NULL, 'abc', 'hash')
    """)
    run(connection, insert)
    fails(
        connection,
        errors.UniqueViolation,
        insert,
        constraint="idempotency_keys_user_id_key_key",
    )


@pytest.mark.parametrize(
    ("status", "body"),
    [
        pytest.param(201, None, id="status without body"),
        pytest.param(None, "{}", id="body without status"),
    ],
)
def test_idempotency_key_responses_are_stored_whole(
    connection: Connection, alice: World, status: int | None, body: str | None
) -> None:
    """DESIGN.md Decisions: a stored idempotent response keeps its status and body
    together.
    """
    fails(
        connection,
        errors.CheckViolation,
        tstring(t"""
            INSERT INTO idempotency_keys (
                user_id,
                key,
                request_hash,
                response_status,
                response_body
            )
            VALUES ({alice.user}, 'abc', 'hash', {status}, {body})
        """),
        constraint="idempotency_keys_response_complete",
    )


def test_deleting_a_user_removes_their_idempotency_keys(
    connection: Connection,
) -> None:
    """DESIGN.md Decisions: idempotency keys are removed with their user and never block
    deleting one.
    """
    user = add_user(connection, "Dana")
    run(
        connection,
        tstring(t"""
            INSERT INTO idempotency_keys (user_id, key, request_hash)
            VALUES ({user}, 'abc', 'hash')
        """),
    )
    run(connection, tstring(t"DELETE FROM users WHERE id = {user}"))
    keys = count(
        connection,
        tstring(t"SELECT count(*) FROM idempotency_keys WHERE user_id = {user}"),
    )
    assert keys == 0


# ===============================
# |   transaction_totals view   |
# ===============================


def test_view_derives_the_total_from_the_line_totals(
    connection: Connection, alice: World
) -> None:
    """DESIGN.md Transactions (Domain Rules): the transaction total is the sum of its
    line totals.
    """
    transaction = add_world_transaction(connection, alice, "3.50", "2.70")
    total = one(
        connection,
        tstring(t"SELECT total FROM transaction_totals WHERE id = {transaction}"),
    )
    assert total == Decimal("6.20")


def test_view_counts_the_lines(connection: Connection, alice: World) -> None:
    """DESIGN.md Constructs: transaction_totals holds each transaction's line count."""
    transaction = add_world_transaction(connection, alice, "3.50", "2.70")
    line_count = one(
        connection,
        tstring(t"SELECT line_count FROM transaction_totals WHERE id = {transaction}"),
    )
    assert line_count == 2


# ==============================
# |   items_information view   |
# ==============================


def test_items_information_has_one_row_per_size_with_all_tags(
    connection: Connection, alice: World
) -> None:
    """DESIGN.md Constructs: items_information has each item size with its item and item
    tags information.
    """
    add_size(connection, alice.item, "1.5", "L")
    tag_item(connection, alice.item, add_tag(connection, alice.user, "Breakfast"))
    rows = ordered_rows(
        connection,
        tstring(t"""
            SELECT user_id, name, item_category_id, tags, size_value
            FROM items_information
            WHERE item_id = {alice.item}
            ORDER BY size_value
        """),
    )
    assert rows == [
        (alice.user, "Milk", alice.item_category, ["Breakfast", "Dairy"], size_value)
        for size_value in (Decimal("1.50"), Decimal("2.00"))
    ]


def test_items_information_shows_sizes_of_untagged_items(
    connection: Connection, alice: World
) -> None:
    """DESIGN.md Constructs: items_information has each item size with its item and item
    tags information.
    """
    run(
        connection,
        tstring(t"DELETE FROM item_tags WHERE item_id = {alice.item}"),
    )
    tags = one(
        connection,
        tstring(t"SELECT tags FROM items_information WHERE id = {alice.item_size}"),
    )
    assert tags == []


# ==========================
# |   updated_at trigger   |
# ==========================


def test_updates_set_updated_at(connection: Connection, alice: World) -> None:
    """DESIGN.md Decisions: a set_updated_at() trigger keeps updated_at current on each
    update.
    """
    past = datetime(2000, 1, 1, tzinfo=UTC)
    run(
        connection,
        tstring(t"""
            UPDATE payees
            SET created_at = {past}, updated_at = {past}
            WHERE id = {alice.payee}
        """),
    )
    row = one_row(
        connection,
        tstring(t"""
            SELECT created_at, updated_at
            FROM payees
            WHERE id = {alice.payee}
        """),
    )
    assert row._asdict() == {
        "created_at": past,
        "updated_at": transaction_time(connection),
    }


def test_every_table_with_updated_at_has_the_trigger(connection: Connection) -> None:
    """DESIGN.md Decisions: every table has a set_updated_at() trigger."""
    tables = connection.execute(
        tstring(t"""
            SELECT pg_class.relname AS name, EXISTS (
                SELECT FROM pg_trigger
                WHERE pg_trigger.tgrelid = pg_class.oid
                    AND pg_trigger.tgfoid = 'set_updated_at()'::regprocedure
            ) AS has_trigger
            FROM pg_class
                JOIN pg_attribute ON pg_attribute.attrelid = pg_class.oid
            WHERE pg_class.relnamespace = 'public'::regnamespace
                AND pg_class.relkind IN ('r', 'p')
                AND pg_attribute.attname = 'updated_at'
                AND NOT pg_attribute.attisdropped
        """)
    ).all()
    assert tables
    assert [table.name for table in tables if not table.has_trigger] == []
