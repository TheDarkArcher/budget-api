"""Tests for the item repository's SQL, against the real database."""

from decimal import Decimal
from uuid import UUID

from records import World, add_item, add_size, add_tag
from sql import rows
from sqlalchemy import Connection, tstring

from app.domain.items import ItemSize, Size, SizeUnit
from app.repositories.items import SQLItemRepository


def test_set_sizes_leaves_another_users_item_unchanged(
    connection: Connection, alice: World, dummy_user: UUID
) -> None:
    SQLItemRepository(connection).set_sizes(
        dummy_user, alice.item, [Size(Decimal(1), SizeUnit.KG)]
    )
    stored_sizes = rows(
        connection,
        tstring(t"""
            SELECT size_value, size_unit
            FROM item_sizes
            WHERE item_id = {alice.item}
        """),
    )
    assert stored_sizes == {(Decimal(2), "L")}


def test_set_tags_leaves_another_users_item_unchanged(
    connection: Connection, alice: World, dummy_user: UUID
) -> None:
    # Alice's own tag, so only the item's owner stands in the way.
    basics = add_tag(connection, alice.user, "Basics")
    SQLItemRepository(connection).set_tags(dummy_user, alice.item, [basics])
    stored_tags = rows(
        connection,
        tstring(t"""
            SELECT tag_id
            FROM item_tags
            WHERE item_id = {alice.item}
        """),
    )
    assert stored_tags == {(alice.tag,)}


def test_current_sizes_are_ordered_by_unit_then_value(
    connection: Connection, drinks: UUID, dummy_user: UUID
) -> None:
    item_id = add_item(connection, dummy_user, drinks, "Milk")
    ten_litres = add_size(connection, item_id, "10", "L")
    two_litres = add_size(connection, item_id, "2", "L")
    half_litre = add_size(connection, item_id, "500", "mL")
    sizes = SQLItemRepository(connection).current_sizes(dummy_user, item_id)
    # mL comes before L in the unit list, and 2 before 10 as numbers.
    assert sizes == (
        ItemSize(half_litre, Decimal(500), SizeUnit.ML, None),
        ItemSize(two_litres, Decimal(2), SizeUnit.L, None),
        ItemSize(ten_litres, Decimal(10), SizeUnit.L, None),
    )
