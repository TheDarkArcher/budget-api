"""Tests for the item repository's SQL, against the real database."""

from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from constants import ARCHIVED_AT
from records import (
    ITEM_SIZES,
    World,
    add_item,
    add_line,
    add_size,
    add_tag,
    add_transaction,
    archive_size,
    delete_world,
    item_size_rows,
    make_world,
    table_archive_time,
    tag_item,
    use_size,
)
from sql import rows, transaction_time, wait_until_blocked
from sqlalchemy import Connection, Engine, tstring

from app.domain.items import ItemSize, Size, SizeUnit
from app.repositories.items import SQLItemRepository

# ============================
# |   Helpers and fixtures   |
# ============================


TWO_LITRES = Size(Decimal(2), SizeUnit.L)
HALF_LITRE = Size(Decimal(500), SizeUnit.ML)


def set_sizes(engine: Engine, user: UUID, item: UUID, sizes: Iterable[Size]) -> None:
    with engine.begin() as connection:
        SQLItemRepository(connection).set_sizes(user, item, sizes)


def item_tag_rows(connection: Connection, item: UUID) -> set[tuple[Any, ...]]:
    """Return an item's tag links as (tag,) rows."""
    return rows(
        connection, tstring(t"SELECT tag_id FROM item_tags WHERE item_id = {item}")
    )


@pytest.fixture
def item_repo(connection: Connection) -> SQLItemRepository:
    return SQLItemRepository(connection)


@pytest.fixture
def milk(connection: Connection, drinks: UUID, dummy_user: UUID) -> UUID:
    return add_item(connection, dummy_user, drinks, "Milk")


@pytest.fixture
def two_litres(connection: Connection, milk: UUID) -> UUID:
    return add_size(connection, milk, "2", "L")


# =================
# |   Set sizes   |
# =================


def test_set_sizes_deletes_a_removed_size_no_transaction_line_uses(
    connection: Connection,
    item_repo: SQLItemRepository,
    milk: UUID,
    two_litres: UUID,
    dummy_user: UUID,
) -> None:
    add_size(connection, milk, "500", "mL")
    item_repo.set_sizes(dummy_user, milk, [TWO_LITRES])
    assert item_size_rows(connection, milk) == {(two_litres, None)}


def test_set_sizes_archives_a_removed_size_a_transaction_line_uses(
    connection: Connection,
    item_repo: SQLItemRepository,
    drinks: UUID,
    milk: UUID,
    two_litres: UUID,
    dummy_user: UUID,
) -> None:
    half_litre = add_size(connection, milk, "500", "mL")
    use_size(connection, dummy_user, drinks, half_litre)
    item_repo.set_sizes(dummy_user, milk, [TWO_LITRES])
    assert item_size_rows(connection, milk) == {
        (two_litres, None),
        (half_litre, transaction_time(connection)),
    }


def test_set_sizes_archives_a_removed_size_a_concurrent_transaction_line_uses(
    engine: Engine,
) -> None:
    # The sizes are set while the line isn't committed yet, so removing its size
    # must wait and then see the line, rather than try to delete the size.
    with engine.connect() as setup:
        carol = make_world(setup, "Carol")
        setup.commit()
    try:
        # The executor comes first so that, on a failure, the connections close
        # and release the line's lock before the executor waits for the sizes.
        with (
            ThreadPoolExecutor(max_workers=1) as executor,
            engine.connect() as buyer,
            engine.connect() as watcher,
        ):
            transaction = add_transaction(
                buyer, carol.user, carol.category, carol.payee
            )
            add_line(buyer, transaction, carol.item_size, "3.50")
            setting = executor.submit(
                set_sizes, engine, carol.user, carol.item, [HALF_LITRE]
            )
            wait_until_blocked(watcher, "%item_sizes%")
            buyer.commit()
            setting.result(timeout=10)
            assert table_archive_time(ITEM_SIZES, watcher, carol.item_size) is not None
    finally:
        with engine.connect() as cleanup:
            delete_world(cleanup, carol)
            cleanup.commit()


def test_set_sizes_replaces_a_size_with_one_of_a_different_value(
    connection: Connection,
    item_repo: SQLItemRepository,
    milk: UUID,
    two_litres: UUID,
    dummy_user: UUID,
) -> None:
    item_repo.set_sizes(dummy_user, milk, [Size(Decimal(3), SizeUnit.L)])
    (three_litres,) = item_repo.current_sizes(dummy_user, milk)
    assert three_litres == ItemSize(three_litres.id, Decimal(3), SizeUnit.L, None)
    assert three_litres.id != two_litres
    assert item_size_rows(connection, milk) == {(three_litres.id, None)}


def test_set_sizes_unarchives_an_archived_size_it_adds_back(
    connection: Connection,
    item_repo: SQLItemRepository,
    milk: UUID,
    two_litres: UUID,
    dummy_user: UUID,
) -> None:
    half_litre = add_size(connection, milk, "500", "mL", archived=True)
    item_repo.set_sizes(dummy_user, milk, [TWO_LITRES, HALF_LITRE])
    assert item_size_rows(connection, milk) == {(two_litres, None), (half_litre, None)}


def test_set_sizes_leaves_an_archived_size_not_given_with_its_archive_time(
    connection: Connection,
    item_repo: SQLItemRepository,
    drinks: UUID,
    milk: UUID,
    two_litres: UUID,
    dummy_user: UUID,
) -> None:
    half_litre = add_size(connection, milk, "500", "mL")
    use_size(connection, dummy_user, drinks, half_litre)
    archive_size(connection, half_litre)
    item_repo.set_sizes(dummy_user, milk, [TWO_LITRES])
    assert item_size_rows(connection, milk) == {
        (two_litres, None),
        (half_litre, ARCHIVED_AT),
    }


def test_set_sizes_keeps_a_size_whose_value_is_the_same_number(
    connection: Connection,
    item_repo: SQLItemRepository,
    milk: UUID,
    two_litres: UUID,
    dummy_user: UUID,
) -> None:
    item_repo.set_sizes(dummy_user, milk, [Size(Decimal("2.00"), SizeUnit.L)])
    assert item_size_rows(connection, milk) == {(two_litres, None)}


def test_set_sizes_leaves_another_users_item_unchanged(
    connection: Connection, item_repo: SQLItemRepository, alice: World, dummy_user: UUID
) -> None:
    item_repo.set_sizes(dummy_user, alice.item, [Size(Decimal(1), SizeUnit.KG)])
    stored_sizes = rows(
        connection,
        tstring(t"""
            SELECT size_value, size_unit
            FROM item_sizes
            WHERE item_id = {alice.item}
        """),
    )
    assert stored_sizes == {(Decimal(2), "L")}


# ================
# |   Set tags   |
# ================


@pytest.mark.usefixtures("two_litres")
def test_set_tags_deletes_the_links_to_tags_it_removes(
    connection: Connection, item_repo: SQLItemRepository, milk: UUID, dummy_user: UUID
) -> None:
    basics = add_tag(connection, dummy_user, "Basics")
    dairy = add_tag(connection, dummy_user, "Dairy")
    tag_item(connection, milk, basics)
    tag_item(connection, milk, dairy)
    item_repo.set_tags(dummy_user, milk, [basics])
    assert item_tag_rows(connection, milk) == {(basics,)}


def test_set_tags_leaves_another_users_item_unchanged(
    connection: Connection, item_repo: SQLItemRepository, alice: World, dummy_user: UUID
) -> None:
    # Alice's own tag, so only the item's owner stands in the way.
    basics = add_tag(connection, alice.user, "Basics")
    item_repo.set_tags(dummy_user, alice.item, [basics])
    assert item_tag_rows(connection, alice.item) == {(alice.tag,)}


# =====================
# |   Current sizes   |
# =====================


def test_current_sizes_are_ordered_by_unit_then_value(
    connection: Connection, item_repo: SQLItemRepository, drinks: UUID, dummy_user: UUID
) -> None:
    item_id = add_item(connection, dummy_user, drinks, "Milk")
    ten_litres = add_size(connection, item_id, "10", "L")
    two_litres = add_size(connection, item_id, "2", "L")
    half_litre = add_size(connection, item_id, "500", "mL")
    sizes = item_repo.current_sizes(dummy_user, item_id)
    # mL comes before L in the unit list, and 2 before 10 as numbers.
    assert sizes == (
        ItemSize(half_litre, Decimal(500), SizeUnit.ML, None),
        ItemSize(two_litres, Decimal(2), SizeUnit.L, None),
        ItemSize(ten_litres, Decimal(10), SizeUnit.L, None),
    )
