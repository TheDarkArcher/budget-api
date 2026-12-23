"""Helpers that insert, archive or read back records, for tests that use rows directly.

The reads cover a category's links, as `link_categories` and `archive_category_link`
set them, an item's sizes and a size's id, and a record's archive time, id or count
from the table a test names. `record_id` looks up the id a parametrized case names.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from constants import ARCHIVED_AT, WRITTEN_USER_ID
from sql import count, one, rows, run
from sqlalchemy import Connection, TextClause, text, tstring

from app.domain.items import SizeUnit
from app.domain.transaction_categories import CategoryType

# Tables for the helpers that read a record back from the table they're given.
ITEM_CATEGORIES = text("item_categories")
ITEM_SIZES = text("item_sizes")
ITEMS = text("items")
PAYEES = text("payees")
TAGS = text("tags")
TRANSACTION_CATEGORIES = text("transaction_categories")


@dataclass
class World:
    """One user's records, linked together, as ``make_world`` inserts them."""

    user: UUID
    transaction_category: UUID
    item_category: UUID
    payee: UUID
    tag: UUID
    item: UUID
    item_size: UUID


def make_world(connection: Connection, name: str) -> World:
    """Insert a user with one of each kind of record except transactions.

    The records are linked together, and their ids are returned.
    """
    user = add_user(connection, name)
    transaction_category = add_transaction_category(connection, user, "Groceries")
    item_category = add_item_category(connection, user, "Food & Drink")
    link_categories(connection, transaction_category, item_category)
    payee = add_payee(connection, user, "Supermarket")
    tag = add_tag(connection, user, "Dairy")
    item = add_item(connection, user, item_category, "Milk")
    item_size = add_size(connection, item, "2", "L")
    tag_item(connection, item, tag)
    return World(user, transaction_category, item_category, payee, tag, item, item_size)


def record_id(record: str, world: World) -> UUID:
    """Return the id a parametrized case names by its attribute in a world.

    The world may be a subclass of ``World`` that adds records to it.
    """
    found: UUID = getattr(world, record)
    return found


def delete_world(connection: Connection, world: World) -> None:
    """Delete a user with all their records, for tests that commit their setup."""
    # Children first; transactions take their lines with them, items their sizes
    # and tag links, and item categories their links, so the transaction category
    # is left unlinked.
    run(connection, tstring(t"DELETE FROM transactions WHERE user_id = {world.user}"))
    run(connection, tstring(t"DELETE FROM items WHERE user_id = {world.user}"))
    run(
        connection,
        tstring(t"DELETE FROM item_categories WHERE user_id = {world.user}"),
    )
    run(
        connection,
        tstring(t"DELETE FROM transaction_categories WHERE user_id = {world.user}"),
    )
    run(connection, tstring(t"DELETE FROM tags WHERE user_id = {world.user}"))
    run(connection, tstring(t"DELETE FROM payees WHERE user_id = {world.user}"))
    run(connection, tstring(t"DELETE FROM users WHERE id = {world.user}"))


def add_user(connection: Connection, name: str) -> UUID:
    """Insert a user and return their id."""
    user: UUID = one(
        connection, tstring(t"INSERT INTO users (name) VALUES ({name}) RETURNING id")
    )
    return user


def add_written_user(connection: Connection) -> None:
    """Insert the user that probe routes write, under the id tests look for."""
    run(
        connection,
        tstring(t"INSERT INTO users (id, name) VALUES ({WRITTEN_USER_ID}, 'Written')"),
    )


def add_transaction_category(
    connection: Connection,
    user: UUID,
    name: str,
    category_type: str = "expense",
    *,
    archived: bool = False,
) -> UUID:
    """Insert a transaction category and return its id.

    An archived category is archived at ``ARCHIVED_AT``.
    """
    category: UUID = one(
        connection,
        tstring(t"""
            INSERT INTO transaction_categories (
                user_id,
                name,
                type,
                archived_at
            )
            VALUES (
                {user},
                {name},
                {CategoryType(category_type)},
                CASE WHEN {archived} THEN {ARCHIVED_AT}::timestamptz END
            )
            RETURNING id
        """),
    )
    return category


def add_item_category(
    connection: Connection, user: UUID, name: str, *, archived: bool = False
) -> UUID:
    """Insert an item category and return its id.

    An archived category is archived at ``ARCHIVED_AT``.
    """
    item_category: UUID = one(
        connection,
        tstring(t"""
            INSERT INTO item_categories (user_id, name, archived_at)
            VALUES (
                {user},
                {name},
                CASE WHEN {archived} THEN {ARCHIVED_AT}::timestamptz END
            )
            RETURNING id
        """),
    )
    return item_category


def link_categories(
    connection: Connection, transaction_category: UUID, item_category: UUID
) -> None:
    """Link a transaction category to an item category."""
    run(
        connection,
        tstring(t"""
            INSERT INTO transaction_category_item_categories (
                transaction_category_id,
                item_category_id
            )
            VALUES (
                {transaction_category},
                {item_category}
            )
        """),
    )


def archive_transaction_category(connection: Connection, category: UUID) -> None:
    """Archive a transaction category, leaving its links as they are.

    The category is archived at ``ARCHIVED_AT``.
    """
    run(
        connection,
        tstring(t"""
            UPDATE transaction_categories
            SET archived_at = {ARCHIVED_AT}
            WHERE id = {category}
        """),
    )


def archive_item_category(connection: Connection, item_category: UUID) -> None:
    """Archive an item category, leaving its links and items as they are.

    The category is archived at ``ARCHIVED_AT``.
    """
    run(
        connection,
        tstring(t"""
            UPDATE item_categories
            SET archived_at = {ARCHIVED_AT}
            WHERE id = {item_category}
        """),
    )


def archive_category_link(
    connection: Connection, transaction_category: UUID, item_category: UUID
) -> None:
    """Archive the link between a transaction category and an item category.

    The link is archived at ``ARCHIVED_AT``.
    """
    run(
        connection,
        tstring(t"""
            UPDATE transaction_category_item_categories
            SET archived_at = {ARCHIVED_AT}
            WHERE transaction_category_id = {transaction_category}
                AND item_category_id = {item_category}
        """),
    )


def transaction_category_link_rows(
    connection: Connection, category: UUID
) -> set[tuple[Any, ...]]:
    """Return a transaction category's links as (item category, archive time) pairs."""
    return rows(
        connection,
        tstring(t"""
            SELECT
                item_category_id,
                archived_at
            FROM transaction_category_item_categories
            WHERE transaction_category_id = {category}
        """),
    )


def item_category_link_rows(
    connection: Connection, item_category: UUID
) -> set[tuple[Any, ...]]:
    """Return an item category's links as (transaction category, archive time) pairs."""
    return rows(
        connection,
        tstring(t"""
            SELECT
                transaction_category_id,
                archived_at
            FROM transaction_category_item_categories
            WHERE item_category_id = {item_category}
        """),
    )


def add_payee(
    connection: Connection, user: UUID, name: str, *, archived: bool = False
) -> UUID:
    """Insert a payee and return its id.

    An archived payee is archived at ``ARCHIVED_AT``.
    """
    payee: UUID = one(
        connection,
        tstring(t"""
            INSERT INTO payees (
                user_id,
                name,
                archived_at
            )
            VALUES (
                {user},
                {name},
                CASE WHEN {archived} THEN {ARCHIVED_AT}::timestamptz END
            )
            RETURNING id
        """),
    )
    return payee


def add_tag(connection: Connection, user: UUID, name: str) -> UUID:
    """Insert a tag and return its id."""
    tag: UUID = one(
        connection,
        tstring(t"""
            INSERT INTO tags (
                user_id,
                name
            )
            VALUES (
                {user},
                {name}
            )
            RETURNING id
        """),
    )
    return tag


def add_item(
    connection: Connection,
    user: UUID,
    item_category: UUID,
    name: str,
    *,
    archived: bool = False,
) -> UUID:
    """Insert an item in an item category and return its id.

    An archived item is archived at ``ARCHIVED_AT``.
    """
    item: UUID = one(
        connection,
        tstring(t"""
            INSERT INTO items (
                user_id,
                name,
                item_category_id,
                archived_at
            )
            VALUES (
                {user},
                {name},
                {item_category},
                CASE WHEN {archived} THEN {ARCHIVED_AT}::timestamptz END
            )
            RETURNING id
        """),
    )
    return item


def archive_item(
    connection: Connection, item: UUID, archived_at: datetime = ARCHIVED_AT
) -> None:
    """Archive an item, leaving its sizes as they are.

    The item is archived at ``ARCHIVED_AT`` unless another time is given.
    """
    run(
        connection,
        tstring(t"""
            UPDATE items
            SET archived_at = {archived_at}
            WHERE id = {item}
        """),
    )


def tag_item(connection: Connection, item: UUID, tag: UUID) -> None:
    """Give an item a tag."""
    run(
        connection,
        tstring(t"""
            INSERT INTO item_tags (
                item_id,
                tag_id
            )
            VALUES (
                {item},
                {tag}
            )
        """),
    )


def add_size(
    connection: Connection, item: UUID, value: str, unit: str, *, archived: bool = False
) -> UUID:
    """Insert one of an item's sizes and return its id.

    An archived size is archived at ``ARCHIVED_AT``.
    """
    size: UUID = one(
        connection,
        tstring(t"""
            INSERT INTO item_sizes (
                item_id,
                size_value,
                size_unit,
                archived_at
            )
            VALUES (
                {item},
                {Decimal(value)},
                {SizeUnit(unit)},
                CASE WHEN {archived} THEN {ARCHIVED_AT}::timestamptz END
            )
            RETURNING id
        """),
    )
    return size


def archive_size(
    connection: Connection, size: UUID, archived_at: datetime = ARCHIVED_AT
) -> None:
    """Archive one of an item's sizes.

    The size is archived at ``ARCHIVED_AT`` unless another time is given.
    """
    run(
        connection,
        tstring(t"""
            UPDATE item_sizes
            SET archived_at = {archived_at}
            WHERE id = {size}
        """),
    )


def item_size_rows(connection: Connection, item: UUID) -> set[tuple[Any, ...]]:
    """Return an item's sizes as (id, archive time) pairs."""
    return rows(
        connection,
        tstring(t"SELECT id, archived_at FROM item_sizes WHERE item_id = {item}"),
    )


def size_id_of(connection: Connection, item: UUID, value: str, unit: str) -> UUID:
    """Return the id of an item's size with the value and unit given."""
    size: UUID = one(
        connection,
        tstring(t"""
            SELECT id
            FROM item_sizes
            WHERE item_id = {item}
                AND size_value = {Decimal(value)}
                AND size_unit = {SizeUnit(unit)}
        """),
    )
    return size


def add_transaction(
    connection: Connection, user: UUID, transaction_category: UUID, payee: UUID
) -> UUID:
    """Insert a transaction with no lines and return its id."""
    transaction: UUID = one(
        connection,
        tstring(t"""
            INSERT INTO transactions (
                user_id,
                occurred_on,
                transaction_category_id,
                payee_id
            )
            VALUES (
                {user},
                '2026-10-23',
                {transaction_category},
                {payee}
            )
            RETURNING id
        """),
    )
    return transaction


def add_line(
    connection: Connection,
    transaction: UUID,
    item_size: UUID,
    line_total: str,
    quantity: str = "1",
) -> UUID:
    """Insert a line of a transaction and return its id."""
    line: UUID = one(
        connection,
        tstring(t"""
            INSERT INTO transaction_lines (
                transaction_id,
                item_size_id,
                quantity,
                line_total
            )
            VALUES (
                {transaction},
                {item_size},
                {Decimal(quantity)},
                {Decimal(line_total)}
            )
            RETURNING id
        """),
    )
    return line


def use_size(
    connection: Connection, user: UUID, item_category: UUID, size: UUID
) -> None:
    """Insert a transaction with a line that uses a size of the category's item."""
    groceries = add_transaction_category(connection, user, "Groceries")
    link_categories(connection, groceries, item_category)
    payee = add_payee(connection, user, "Supermarket")
    transaction = add_transaction(connection, user, groceries, payee)
    add_line(connection, transaction, size, "3.50")


def table_archive_time(
    table: TextClause, connection: Connection, record: UUID
) -> datetime | None:
    """Return when a record in the table was archived, or ``None`` if it's active."""
    archived_at: datetime | None = one(
        connection, tstring(t"SELECT archived_at FROM {table} WHERE id = {record}")
    )
    return archived_at


def table_id_named(
    table: TextClause, connection: Connection, name: str, user: UUID
) -> UUID:
    """Return the id of the user's record in the table with the name."""
    record: UUID = one(
        connection,
        tstring(t"""
            SELECT id
            FROM {table}
            WHERE user_id = {user}
                AND name = {name}
        """),
    )
    return record


def table_rows_count(table: TextClause, connection: Connection, user: UUID) -> int:
    """Return how many records the user has in the table."""
    return count(
        connection, tstring(t"SELECT count(*) FROM {table} WHERE user_id = {user}")
    )
