"""Tests for the item repository's SQL, against the real database."""

from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from constants import ARCHIVED_AT, EARLIER, HALF_LITRE, TWO_LITRES
from records import (
    ITEM_CATEGORIES,
    ITEM_SIZES,
    ITEMS,
    World,
    add_item,
    add_item_category,
    add_line,
    add_size,
    add_tag,
    add_transaction,
    archive_item,
    archive_item_category,
    archive_size,
    item_size_rows,
    size_id_of,
    table_archive_time,
    tag_item,
    use_size,
)
from sql import rows, run, transaction_time, wait_until_blocked
from sqlalchemy import Connection, Engine, tstring

from app.core.errors import InvalidReferenceError
from app.domain.items import (
    Item,
    ItemCriteria,
    ItemSize,
    ItemSort,
    ItemWithCategory,
    Size,
    SizeUnit,
)
from app.domain.lists import ArchivedFilter, RecordPage, SortOrder
from app.domain.references import Reference
from app.domain.tags import Tag
from app.repositories.item_categories import SQLItemCategoryRepository
from app.repositories.items import SQLItemRepository
from app.services import item_categories, items

# ============================
# |   Helpers and fixtures   |
# ============================


def set_sizes(engine: Engine, user: UUID, item: UUID, sizes: Iterable[Size]) -> None:
    """Set an item's sizes with the repository, in its own database transaction.

    For the concurrency tests, which run it in another thread while a second
    connection holds locks. To set up a record, use the helpers in ``records``.
    """
    with engine.begin() as connection:
        SQLItemRepository(connection).set_sizes(user, item, sizes)


def create_item(engine: Engine, user: UUID, item_category: UUID) -> None:
    """Create an item with the repository, in its own database transaction.

    For the concurrency tests, which run it in another thread while a second
    connection holds locks. To set up a record, use the helpers in ``records``.
    """
    with engine.begin() as connection:
        SQLItemRepository(connection).create(user, "Juice", item_category)


def archive_item_category_and_its_items(
    engine: Engine, user: UUID, item_category: UUID
) -> None:
    """Archive an item category with the service, in its own database transaction.

    For the concurrency tests, which run it in another thread while a second
    connection holds locks, or call it to set up an item category archived
    together with its items and their sizes. For other setup, use the helpers
    in ``records``.
    """
    with engine.begin() as connection:
        item_categories.archive_item_category(
            SQLItemCategoryRepository(connection),
            SQLItemRepository(connection),
            user,
            item_category,
        )


def unarchive_item_category_and_its_items(
    engine: Engine, user: UUID, item_category: UUID
) -> None:
    """Unarchive an item category with the service, in its own database transaction.

    For the concurrency tests, which run it in another thread while a second
    connection holds locks. To set up a record, use the helpers in ``records``.
    """
    with engine.begin() as connection:
        item_categories.unarchive_item_category(
            SQLItemCategoryRepository(connection),
            SQLItemRepository(connection),
            user,
            item_category,
        )


def lock_item_as_a_delete_does(connection: Connection, item: UUID) -> None:
    """Lock an item as deleting it does before the delete cascades to its sizes."""
    run(connection, tstring(t"SELECT FROM items WHERE id = {item} FOR UPDATE"))


def move_item(engine: Engine, user: UUID, item: UUID, item_category: UUID) -> None:
    """Move an item with the repository, in its own database transaction.

    For the concurrency tests, which run it in another thread while a second
    connection holds locks. To set up a record, use the helpers in ``records``.
    """
    with engine.begin() as connection:
        SQLItemRepository(connection).update(user, item, "Milk", item_category)


def unarchive_item(engine: Engine, user: UUID, item: UUID) -> None:
    """Unarchive an item with the repository, in its own database transaction.

    For the concurrency tests, which run it in another thread while a second
    connection holds locks. To set up a record, use the helpers in ``records``.
    """
    with engine.begin() as connection:
        SQLItemRepository(connection).unarchive(user, item)


def item_tag_rows(connection: Connection, item: UUID) -> set[tuple[Any, ...]]:
    """Return an item's tag links as (tag,) rows."""
    return rows(
        connection, tstring(t"SELECT tag_id FROM item_tags WHERE item_id = {item}")
    )


def listed_by_item_category(
    connection: Connection,
    item_repo: SQLItemRepository,
    user: UUID,
    order: SortOrder,
    items_by_category: dict[str, list[str]],
) -> tuple[RecordPage[ItemWithCategory], dict[str, ItemWithCategory]]:
    """List the items given, each in its item category, sorted by item category.

    ``items_by_category`` maps each item category's name to the names of its items.
    Item names must be unique across all item categories. Returns the page and the
    row expected for each item, by item name.
    """
    expected_rows = {}
    for category_name, item_names in items_by_category.items():
        category = add_item_category(connection, user, category_name)
        for name in item_names:
            expected_rows[name] = ItemWithCategory(
                item=Item(
                    id=add_item(connection, user, category, name),
                    name=name,
                    item_category_id=category,
                    archived_at=None,
                ),
                item_category=Reference(
                    id=category, name=category_name, archived_at=None
                ),
            )
    criteria = ItemCriteria(
        q="",
        archived=ArchivedFilter.FALSE,
        sort=ItemSort.ITEM_CATEGORY,
        order=order,
        page=1,
        page_size=10,
        item_category_id=None,
        tag_ids=frozenset(),
        transaction_category_id=None,
    )
    return item_repo.list(user, criteria), expected_rows


@pytest.fixture
def item_repo(connection: Connection) -> SQLItemRepository:
    return SQLItemRepository(connection)


@pytest.fixture
def two_litres_of_milk(connection: Connection, milk: UUID) -> UUID:
    return add_size(connection, milk, "2", "L")


# =========================
# |   Create and update   |
# =========================


def test_create_raises_invalid_reference_for_an_archived_item_category(
    connection: Connection, item_repo: SQLItemRepository, dummy_user: UUID
) -> None:
    """DESIGN.md Archiving and Deleting: an item can't be created in an archived item
    category.
    """
    old = add_item_category(connection, dummy_user, "Old", archived=True)
    with pytest.raises(InvalidReferenceError) as raised:
        item_repo.create(dummy_user, "Milk", old)
    assert raised.value.ids == {old}


def test_create_raises_invalid_reference_if_the_item_category_is_archived_concurrently(
    engine: Engine, carol: World
) -> None:
    """DESIGN.md Archiving and Deleting: an item can't be created in an archived item
    category, enforced in Data access.
    """
    # The item is created while its item category's archive isn't committed yet,
    # so it must wait and then see the item category as archived, rather than
    # create an active item the archive missed.
    # The executor comes first so that, on a failure, the connections close
    # and release the archive's lock before the executor waits for the item.
    with (
        ThreadPoolExecutor(max_workers=1) as executor,
        engine.connect() as archiver,
        engine.connect() as watcher,
    ):
        archive_item_category(archiver, carol.item_category)
        creating = executor.submit(create_item, engine, carol.user, carol.item_category)
        wait_until_blocked(watcher, "%item_categories%")
        archiver.commit()
        with pytest.raises(InvalidReferenceError):
            creating.result(timeout=10)


def test_an_item_category_archived_while_an_item_is_created_archives_the_item(
    engine: Engine, carol: World
) -> None:
    """DESIGN.md Archiving and Deleting: archiving cascades down from item categories to
    items.
    """
    # The item category is archived while the item's create isn't committed
    # yet, so the archive must wait and then archive the item with the item
    # category, rather than miss it and leave it active.
    # The executor comes first so that, on a failure, the connections close
    # and release the create's lock before the executor waits for the archive.
    with (
        ThreadPoolExecutor(max_workers=1) as executor,
        engine.connect() as creator,
        engine.connect() as watcher,
    ):
        juice = SQLItemRepository(creator).create(
            carol.user, "Juice", carol.item_category
        )
        archiving = executor.submit(
            archive_item_category_and_its_items,
            engine,
            carol.user,
            carol.item_category,
        )
        wait_until_blocked(watcher, "%item_categories%")
        creator.commit()
        archiving.result(timeout=10)
        assert table_archive_time(ITEMS, watcher, juice.id) is not None


@pytest.mark.usefixtures("two_litres_of_milk")
def test_update_raises_invalid_reference_for_an_archived_item_category(
    connection: Connection,
    item_repo: SQLItemRepository,
    milk: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Archiving and Deleting: an item can't be moved to an archived item
    category.
    """
    old = add_item_category(connection, dummy_user, "Old", archived=True)
    with pytest.raises(InvalidReferenceError) as raised:
        item_repo.update(dummy_user, milk, "Milk", old)
    assert raised.value.ids == {old}


def test_update_raises_invalid_reference_if_the_item_category_is_archived_concurrently(
    engine: Engine, carol: World
) -> None:
    """DESIGN.md Archiving and Deleting: an item can't be moved to an archived item
    category, enforced in Data access.
    """
    # The item is moved while its new item category's archive isn't committed
    # yet, so it must wait and then see the item category as archived, rather
    # than move an active item into it.
    with engine.begin() as setup:
        household = add_item_category(setup, carol.user, "Household")
    # The executor comes first so that, on a failure, the connections close
    # and release the archive's lock before the executor waits for the item.
    with (
        ThreadPoolExecutor(max_workers=1) as executor,
        engine.connect() as archiver,
        engine.connect() as watcher,
    ):
        archive_item_category(archiver, household)
        moving = executor.submit(move_item, engine, carol.user, carol.item, household)
        wait_until_blocked(watcher, "%item_categories%")
        archiver.commit()
        with pytest.raises(InvalidReferenceError):
            moving.result(timeout=10)


def test_an_item_category_archived_while_an_item_is_moved_to_it_archives_the_item(
    engine: Engine, carol: World
) -> None:
    """DESIGN.md Archiving and Deleting: archiving cascades down from item categories to
    items.
    """
    # The item category is archived while the item's move to it isn't committed
    # yet, so the archive must wait and then archive the item with the item
    # category, rather than miss it and leave it active.
    with engine.begin() as setup:
        household = add_item_category(setup, carol.user, "Household")
    # The executor comes first so that, on a failure, the connections close
    # and release the move's lock before the executor waits for the archive.
    with (
        ThreadPoolExecutor(max_workers=1) as executor,
        engine.connect() as mover,
        engine.connect() as watcher,
    ):
        SQLItemRepository(mover).update(carol.user, carol.item, "Milk", household)
        archiving = executor.submit(
            archive_item_category_and_its_items, engine, carol.user, household
        )
        wait_until_blocked(watcher, "%item_categories%")
        mover.commit()
        archiving.result(timeout=10)
        assert table_archive_time(ITEMS, watcher, carol.item) is not None


# =================
# |   Set sizes   |
# =================


def test_set_sizes_deletes_a_removed_size_no_transaction_line_uses(
    connection: Connection,
    item_repo: SQLItemRepository,
    milk: UUID,
    two_litres_of_milk: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Archiving and Deleting: removing a size deletes it if no transaction
    line uses it.
    """
    add_size(connection, milk, "500", "mL")
    item_repo.set_sizes(dummy_user, milk, [TWO_LITRES])
    assert item_size_rows(connection, milk) == {(two_litres_of_milk, None)}


def test_set_sizes_archives_a_removed_size_a_transaction_line_uses(
    connection: Connection,
    item_repo: SQLItemRepository,
    drinks: UUID,
    milk: UUID,
    two_litres_of_milk: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Archiving and Deleting: removing a size archives it if a transaction
    line uses it.
    """
    half_litre = add_size(connection, milk, "500", "mL")
    use_size(connection, dummy_user, drinks, half_litre)
    item_repo.set_sizes(dummy_user, milk, [TWO_LITRES])
    assert item_size_rows(connection, milk) == {
        (two_litres_of_milk, None),
        (half_litre, transaction_time(connection)),
    }


def test_set_sizes_archives_a_removed_size_a_concurrent_transaction_line_uses(
    engine: Engine, carol: World
) -> None:
    """DESIGN.md Archiving and Deleting: removing a size archives it if a transaction
    line uses it.
    """
    # The sizes are set while the line isn't committed yet, so removing its size
    # must wait and then see the line, rather than try to delete the size.
    # The executor comes first so that, on a failure, the connections close
    # and release the line's lock before the executor waits for the sizes.
    with (
        ThreadPoolExecutor(max_workers=1) as executor,
        engine.connect() as buyer,
        engine.connect() as watcher,
    ):
        transaction = add_transaction(
            buyer, carol.user, carol.transaction_category, carol.payee
        )
        add_line(buyer, transaction, carol.item_size, "3.50")
        setting = executor.submit(
            set_sizes, engine, carol.user, carol.item, [HALF_LITRE]
        )
        wait_until_blocked(watcher, "%item_sizes%")
        buyer.commit()
        setting.result(timeout=10)
        assert table_archive_time(ITEM_SIZES, watcher, carol.item_size) is not None


def test_set_sizes_replaces_a_size_with_one_of_a_different_value(
    connection: Connection,
    item_repo: SQLItemRepository,
    milk: UUID,
    two_litres_of_milk: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Archiving and Deleting: changing a size removes it and adds the new
    one.
    """
    assert item_size_rows(connection, milk) == {(two_litres_of_milk, None)}
    item_repo.set_sizes(dummy_user, milk, [Size(Decimal(3), SizeUnit.L)])
    three_litres = size_id_of(connection, milk, "3", "L")
    assert item_size_rows(connection, milk) == {(three_litres, None)}


def test_set_sizes_unarchives_an_archived_size_it_adds_back(
    connection: Connection,
    item_repo: SQLItemRepository,
    milk: UUID,
    two_litres_of_milk: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Archiving and Deleting: adding a size that matches an archived one
    unarchives it.
    """
    half_litre = add_size(connection, milk, "500", "mL", archived=True)
    item_repo.set_sizes(dummy_user, milk, [TWO_LITRES, HALF_LITRE])
    assert item_size_rows(connection, milk) == {
        (two_litres_of_milk, None),
        (half_litre, None),
    }


def test_set_sizes_leaves_an_archived_size_not_given_with_its_archive_time(
    connection: Connection,
    item_repo: SQLItemRepository,
    drinks: UUID,
    milk: UUID,
    two_litres_of_milk: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Archiving and Deleting: an archived record keeps the time it was
    archived.
    """
    half_litre = add_size(connection, milk, "500", "mL")
    use_size(connection, dummy_user, drinks, half_litre)
    archive_size(connection, half_litre)
    item_repo.set_sizes(dummy_user, milk, [TWO_LITRES])
    assert item_size_rows(connection, milk) == {
        (two_litres_of_milk, None),
        (half_litre, ARCHIVED_AT),
    }


def test_set_sizes_keeps_a_size_whose_value_is_the_same_number(
    connection: Connection,
    item_repo: SQLItemRepository,
    milk: UUID,
    two_litres_of_milk: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Items: a size is identified by its value and unit, with values compared
    as numbers.
    """
    item_repo.set_sizes(dummy_user, milk, [Size(Decimal("2.00"), SizeUnit.L)])
    assert item_size_rows(connection, milk) == {(two_litres_of_milk, None)}


def test_set_sizes_leaves_another_users_item_unchanged(
    connection: Connection, item_repo: SQLItemRepository, alice: World, dummy_user: UUID
) -> None:
    """DESIGN.md Users (Skeleton): each user only ever sees their own data."""
    item_repo.set_sizes(dummy_user, alice.item, [Size(Decimal(1), SizeUnit.KG)])
    assert item_size_rows(connection, alice.item) == {(alice.item_size, None)}


# ================
# |   Set tags   |
# ================


@pytest.mark.usefixtures("two_litres_of_milk")
def test_set_tags_deletes_the_links_to_tags_it_removes(
    connection: Connection, item_repo: SQLItemRepository, milk: UUID, dummy_user: UUID
) -> None:
    """DESIGN.md Decisions: an edit to an item deletes the tag links it removes, rather
    than archiving them.
    """
    basics = add_tag(connection, dummy_user, "Basics")
    dairy = add_tag(connection, dummy_user, "Dairy")
    tag_item(connection, milk, basics)
    tag_item(connection, milk, dairy)
    item_repo.set_tags(dummy_user, milk, [basics])
    assert item_tag_rows(connection, milk) == {(basics,)}


def test_set_tags_leaves_another_users_item_unchanged(
    connection: Connection, item_repo: SQLItemRepository, alice: World, dummy_user: UUID
) -> None:
    """DESIGN.md Users (Skeleton): each user only ever sees their own data."""
    # Alice's own tag, so only the item's owner stands in the way.
    basics = add_tag(connection, alice.user, "Basics")
    item_repo.set_tags(dummy_user, alice.item, [basics])
    assert item_tag_rows(connection, alice.item) == {(alice.tag,)}


# =====================
# |   Current sizes   |
# =====================


def test_current_sizes_are_ordered_by_unit_then_value(
    connection: Connection, item_repo: SQLItemRepository, milk: UUID, dummy_user: UUID
) -> None:
    """DESIGN.md Items: an item's sizes are listed by unit, in the fixed list's order,
    then by value.
    """
    ten_litres = add_size(connection, milk, "10", "L")
    two_litres = add_size(connection, milk, "2", "L")
    half_litre = add_size(connection, milk, "500", "mL")
    sizes = item_repo.current_sizes(dummy_user, milk)
    # mL comes before L in the unit list, and 2 before 10 as numbers.
    assert sizes == (
        ItemSize(half_litre, Decimal(500), SizeUnit.ML, None),
        ItemSize(two_litres, Decimal(2), SizeUnit.L, None),
        ItemSize(ten_litres, Decimal(10), SizeUnit.L, None),
    )


# ==================
# |   List sizes   |
# ==================


def test_list_sizes_are_ordered_by_unit_then_value(
    connection: Connection, item_repo: SQLItemRepository, milk: UUID, dummy_user: UUID
) -> None:
    """DESIGN.md Items: an item's sizes are listed by unit, in the fixed list's order,
    then by value.
    """
    ten_litres = add_size(connection, milk, "10", "L", archived=True)
    two_litres = add_size(connection, milk, "2", "L")
    half_litre = add_size(connection, milk, "500", "mL", archived=True)
    sizes = item_repo.list_sizes(dummy_user, milk, ArchivedFilter.ALL)
    # mL comes before L in the unit list, and 2 before 10 as numbers.
    assert sizes == (
        ItemSize(half_litre, Decimal(500), SizeUnit.ML, ARCHIVED_AT),
        ItemSize(two_litres, Decimal(2), SizeUnit.L, None),
        ItemSize(ten_litres, Decimal(10), SizeUnit.L, ARCHIVED_AT),
    )


# ===================
# |   Linked tags   |
# ===================


def test_linked_tags_are_ordered_by_name_ignoring_case(
    connection: Connection, item_repo: SQLItemRepository, milk: UUID, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: nested lists, such as an item's tags, are ordered
    case-insensitively by name, then id.
    """
    zesty = add_tag(connection, dummy_user, "Zesty")
    basics = add_tag(connection, dummy_user, "basics")
    tag_item(connection, milk, zesty)
    tag_item(connection, milk, basics)
    assert item_repo.linked_tags(dummy_user, milk) == (
        Tag(basics, "basics"),
        Tag(zesty, "Zesty"),
    )


# ============
# |   List   |
# ============


def test_list_sorted_by_item_category_orders_by_category_then_item_name_ignoring_case(
    connection: Connection, item_repo: SQLItemRepository, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: ?sort=itemCategory orders case-insensitively by item
    category name, then item name.
    """
    page, expected_rows = listed_by_item_category(
        connection,
        item_repo,
        dummy_user,
        SortOrder.ASC,
        {"Pantry": ["Zest", "apple"], "bakery": ["Bread"]},
    )
    assert page == RecordPage(
        [expected_rows[name] for name in ["Bread", "apple", "Zest"]], 3
    )


def test_list_sorted_by_item_category_in_descending_order_reverses_both_keys(
    connection: Connection, item_repo: SQLItemRepository, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: lists take ?order=asc|desc."""
    page, expected_rows = listed_by_item_category(
        connection,
        item_repo,
        dummy_user,
        SortOrder.DESC,
        {"Pantry": ["Zest", "apple"], "bakery": ["Bread"]},
    )
    assert page == RecordPage(
        [expected_rows[name] for name in ["Zest", "apple", "Bread"]], 3
    )


# =============================
# |   Archive and unarchive   |
# =============================


def test_archive_sizes_archives_the_active_sizes_at_the_time_given(
    connection: Connection,
    item_repo: SQLItemRepository,
    milk: UUID,
    two_litres_of_milk: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Archiving and Deleting: records archived by a cascade get the same
    archive time as the record that started it.
    """
    half_litre = add_size(connection, milk, "500", "mL")
    archive_size(connection, half_litre, EARLIER)
    archive_item(connection, milk)
    item_repo.archive_sizes(dummy_user, milk, ARCHIVED_AT)
    assert item_size_rows(connection, milk) == {
        (two_litres_of_milk, ARCHIVED_AT),
        (half_litre, EARLIER),
    }


def test_archive_sizes_leaves_another_users_item_unchanged(
    connection: Connection,
    item_repo: SQLItemRepository,
    alice: World,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Users (Skeleton): each user only ever sees their own data."""
    item_repo.archive_sizes(dummy_user, alice.item, ARCHIVED_AT)
    assert item_size_rows(connection, alice.item) == {(alice.item_size, None)}


def test_unarchive_sizes_restores_only_the_sizes_archived_at_the_time_given(
    connection: Connection,
    item_repo: SQLItemRepository,
    milk: UUID,
    two_litres_of_milk: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Archiving and Deleting: unarchiving restores what was archived with
    it.
    """
    half_litre = add_size(connection, milk, "500", "mL")
    archive_size(connection, half_litre, EARLIER)
    archive_size(connection, two_litres_of_milk)
    # The service unarchives the item before its sizes, so the sizes come back
    # to an active item.
    item_repo.unarchive_sizes(dummy_user, milk, ARCHIVED_AT)
    assert item_size_rows(connection, milk) == {
        (two_litres_of_milk, None),
        (half_litre, EARLIER),
    }


def test_unarchive_sizes_leaves_another_users_item_unchanged(
    connection: Connection,
    item_repo: SQLItemRepository,
    alice: World,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Users (Skeleton): each user only ever sees their own data."""
    archive_size(connection, alice.item_size)
    archive_item(connection, alice.item)
    item_repo.unarchive_sizes(dummy_user, alice.item, ARCHIVED_AT)
    assert item_size_rows(connection, alice.item) == {(alice.item_size, ARCHIVED_AT)}


def test_unarchive_returns_none_for_an_item_whose_item_category_is_archived(
    connection: Connection,
    item_repo: SQLItemRepository,
    drinks: UUID,
    milk: UUID,
    two_litres_of_milk: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Archiving and Deleting: an item can't be unarchived while its item
    category is archived.
    """
    archive_size(connection, two_litres_of_milk)
    archive_item(connection, milk)
    archive_item_category(connection, drinks)
    assert item_repo.unarchive(dummy_user, milk) is None


def test_unarchive_leaves_an_item_archived_while_its_item_category_is_archived(
    connection: Connection,
    item_repo: SQLItemRepository,
    drinks: UUID,
    milk: UUID,
    two_litres_of_milk: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Archiving and Deleting: an item can't be unarchived while its item
    category is archived.
    """
    archive_size(connection, two_litres_of_milk)
    archive_item(connection, milk)
    archive_item_category(connection, drinks)
    item_repo.unarchive(dummy_user, milk)
    assert table_archive_time(ITEMS, connection, milk) == ARCHIVED_AT


def test_unarchive_leaves_an_item_archived_if_its_category_is_archived_concurrently(
    engine: Engine, carol: World
) -> None:
    """DESIGN.md Archiving and Deleting: an item can't be unarchived while its item
    category is archived, enforced in Data access.
    """
    # The item is unarchived while its item category's archive isn't committed
    # yet, so it must wait and then see the item category as archived, rather
    # than unarchive the item into it.
    with engine.begin() as setup:
        archive_size(setup, carol.item_size)
        archive_item(setup, carol.item)
    # The executor comes first so that, on a failure, the connections close
    # and release the archive's lock before the executor waits for the item.
    with (
        ThreadPoolExecutor(max_workers=1) as executor,
        engine.connect() as archiver,
        engine.connect() as watcher,
    ):
        archive_item_category(archiver, carol.item_category)
        unarchiving = executor.submit(unarchive_item, engine, carol.user, carol.item)
        wait_until_blocked(watcher, "%items%")
        archiver.commit()
        unarchiving.result(timeout=10)
        assert table_archive_time(ITEMS, watcher, carol.item) == ARCHIVED_AT


def test_an_item_category_archived_while_an_item_is_unarchived_archives_the_item(
    engine: Engine, carol: World
) -> None:
    """DESIGN.md Archiving and Deleting: archiving cascades down from item categories to
    items to item sizes.
    """
    # The item category is archived while the item's unarchive isn't committed
    # yet, so the archive must wait and then archive the item and its sizes
    # with the item category, rather than miss the restored sizes.
    with engine.begin() as setup:
        archive_size(setup, carol.item_size)
        archive_item(setup, carol.item)
    # The executor comes first so that, on a failure, the connections close
    # and release the unarchive's locks before the executor waits for the archive.
    with (
        ThreadPoolExecutor(max_workers=1) as executor,
        engine.connect() as unarchiver,
        engine.connect() as watcher,
    ):
        items.unarchive_item(
            SQLItemRepository(unarchiver),
            SQLItemCategoryRepository(unarchiver),
            carol.user,
            carol.item,
        )
        archiving = executor.submit(
            archive_item_category_and_its_items,
            engine,
            carol.user,
            carol.item_category,
        )
        wait_until_blocked(watcher, "%item_categories%")
        unarchiver.commit()
        archiving.result(timeout=10)
        expected_archived_at = table_archive_time(ITEMS, watcher, carol.item)
        assert expected_archived_at is not None
        assert item_size_rows(watcher, carol.item) == {
            (carol.item_size, expected_archived_at)
        }


def test_archive_keeps_its_archive_time_if_its_item_category_is_archived_concurrently(
    engine: Engine, carol: World
) -> None:
    """DESIGN.md Archiving and Deleting: an archived record keeps the time it was
    archived.
    """
    # The item category is archived while the item's archive isn't committed
    # yet, so the item category's archive must wait for it, rather than both
    # holding locks the other is waiting for.
    # The executor comes first so that, on a failure, the connections close
    # and release the item's locks before the executor waits for the archive.
    with (
        ThreadPoolExecutor(max_workers=1) as executor,
        engine.connect() as archiver,
        engine.connect() as watcher,
    ):
        archived = items.archive_item(
            SQLItemRepository(archiver),
            SQLItemCategoryRepository(archiver),
            carol.user,
            carol.item,
        )
        expected_archived_at = archived.item.archived_at
        archiving_category = executor.submit(
            archive_item_category_and_its_items,
            engine,
            carol.user,
            carol.item_category,
        )
        wait_until_blocked(watcher, "%item_categories%")
        archiver.commit()
        archiving_category.result(timeout=10)
        assert table_archive_time(ITEMS, watcher, carol.item) == expected_archived_at
        assert item_size_rows(watcher, carol.item) == {
            (carol.item_size, expected_archived_at)
        }


def test_archiving_an_item_category_locks_its_items_before_their_sizes(
    engine: Engine, carol: World
) -> None:
    """DESIGN.md Decisions: a database transaction locks items before item sizes."""
    # The item category is archived between the delete's locks on the item and on
    # its sizes. The archive must wait for the item before it locks any sizes, or
    # the two would deadlock when the delete reaches them.
    with engine.begin() as setup:
        juice = add_item(setup, carol.user, carol.item_category, "Juice")
        add_size(setup, juice, "1", "L")
    # The executor comes first so that, on a failure, the connections close
    # and release the delete's locks before the executor waits for the archive.
    with (
        ThreadPoolExecutor(max_workers=1) as executor,
        engine.connect() as deleter,
        engine.connect() as watcher,
    ):
        lock_item_as_a_delete_does(deleter, juice)
        archiving = executor.submit(
            archive_item_category_and_its_items,
            engine,
            carol.user,
            carol.item_category,
        )
        wait_until_blocked(watcher, "%UPDATE items%")
        items.delete_item(SQLItemRepository(deleter), carol.user, juice)
        deleter.commit()
        archiving.result(timeout=10)
        expected_archived_at = table_archive_time(
            ITEM_CATEGORIES, watcher, carol.item_category
        )
        assert expected_archived_at is not None
        assert table_archive_time(ITEMS, watcher, carol.item) == expected_archived_at
        assert item_size_rows(watcher, carol.item) == {
            (carol.item_size, expected_archived_at)
        }


def test_unarchiving_an_item_category_locks_its_items_before_their_sizes(
    engine: Engine, carol: World
) -> None:
    """DESIGN.md Decisions: a database transaction locks items before item sizes."""
    # The item category is unarchived between the delete's locks on the item and
    # on its sizes, which must not deadlock, as above.
    with engine.begin() as setup:
        juice = add_item(setup, carol.user, carol.item_category, "Juice")
        add_size(setup, juice, "1", "L")
    archive_item_category_and_its_items(engine, carol.user, carol.item_category)
    # The executor comes first so that, on a failure, the connections close
    # and release the delete's locks before the executor waits for the unarchive.
    with (
        ThreadPoolExecutor(max_workers=1) as executor,
        engine.connect() as deleter,
        engine.connect() as watcher,
    ):
        expected_archived_at = table_archive_time(ITEMS, watcher, carol.item)
        assert expected_archived_at is not None
        assert item_size_rows(watcher, carol.item) == {
            (carol.item_size, expected_archived_at)
        }
        lock_item_as_a_delete_does(deleter, juice)
        unarchiving = executor.submit(
            unarchive_item_category_and_its_items,
            engine,
            carol.user,
            carol.item_category,
        )
        wait_until_blocked(watcher, "%UPDATE items%")
        items.delete_item(SQLItemRepository(deleter), carol.user, juice)
        deleter.commit()
        unarchiving.result(timeout=10)
        assert table_archive_time(ITEMS, watcher, carol.item) is None
        assert item_size_rows(watcher, carol.item) == {(carol.item_size, None)}


def test_archive_in_category_archives_the_active_items_and_sizes_at_the_time_given(
    connection: Connection,
    item_repo: SQLItemRepository,
    drinks: UUID,
    milk: UUID,
    two_litres_of_milk: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Archiving and Deleting: archiving cascades from item categories to
    items to item sizes, with the same archive time.
    """
    item_repo.archive_in_category(dummy_user, drinks, ARCHIVED_AT)
    assert table_archive_time(ITEMS, connection, milk) == ARCHIVED_AT
    assert item_size_rows(connection, milk) == {(two_litres_of_milk, ARCHIVED_AT)}


def test_archive_in_category_leaves_archived_items_and_sizes_with_their_archive_time(
    connection: Connection,
    item_repo: SQLItemRepository,
    drinks: UUID,
    milk: UUID,
    two_litres_of_milk: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Archiving and Deleting: an archived record keeps the time it was
    archived.
    """
    half_litre = add_size(connection, milk, "500", "mL")
    archive_size(connection, half_litre, EARLIER)
    juice = add_item(connection, dummy_user, drinks, "Juice")
    one_litre = add_size(connection, juice, "1", "L")
    archive_size(connection, one_litre, EARLIER)
    archive_item(connection, juice, EARLIER)
    item_repo.archive_in_category(dummy_user, drinks, ARCHIVED_AT)
    assert table_archive_time(ITEMS, connection, milk) == ARCHIVED_AT
    assert item_size_rows(connection, milk) == {
        (two_litres_of_milk, ARCHIVED_AT),
        (half_litre, EARLIER),
    }
    assert table_archive_time(ITEMS, connection, juice) == EARLIER
    assert item_size_rows(connection, juice) == {(one_litre, EARLIER)}


def test_archive_in_category_leaves_other_categories_items_active(
    connection: Connection,
    item_repo: SQLItemRepository,
    milk: UUID,
    two_litres_of_milk: UUID,
    snacks: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Archiving and Deleting: archiving cascades down from an item category
    to its own items.
    """
    item_repo.archive_in_category(dummy_user, snacks, ARCHIVED_AT)
    assert table_archive_time(ITEMS, connection, milk) is None
    assert item_size_rows(connection, milk) == {(two_litres_of_milk, None)}


def test_archive_in_category_leaves_another_users_items_unchanged(
    connection: Connection,
    item_repo: SQLItemRepository,
    alice: World,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Users (Skeleton): each user only ever sees their own data."""
    item_repo.archive_in_category(dummy_user, alice.item_category, ARCHIVED_AT)
    assert table_archive_time(ITEMS, connection, alice.item) is None
    assert item_size_rows(connection, alice.item) == {(alice.item_size, None)}


def test_unarchive_in_category_restores_the_items_and_sizes_archived_at_the_time_given(
    connection: Connection,
    item_repo: SQLItemRepository,
    drinks: UUID,
    milk: UUID,
    two_litres_of_milk: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Archiving and Deleting: unarchiving restores what was archived with
    it.
    """
    archive_size(connection, two_litres_of_milk)
    archive_item(connection, milk)
    item_repo.unarchive_in_category(dummy_user, drinks, ARCHIVED_AT)
    assert table_archive_time(ITEMS, connection, milk) is None
    assert item_size_rows(connection, milk) == {(two_litres_of_milk, None)}


def test_unarchive_in_category_leaves_items_and_sizes_archived_at_another_time(
    connection: Connection,
    item_repo: SQLItemRepository,
    drinks: UUID,
    milk: UUID,
    two_litres_of_milk: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Archiving and Deleting: unarchiving restores only what was archived
    with it.
    """
    half_litre = add_size(connection, milk, "500", "mL")
    archive_size(connection, half_litre, EARLIER)
    juice = add_item(connection, dummy_user, drinks, "Juice")
    one_litre = add_size(connection, juice, "1", "L")
    archive_size(connection, one_litre, EARLIER)
    archive_item(connection, juice, EARLIER)
    archive_size(connection, two_litres_of_milk)
    archive_item(connection, milk)
    item_repo.unarchive_in_category(dummy_user, drinks, ARCHIVED_AT)
    assert table_archive_time(ITEMS, connection, milk) is None
    assert item_size_rows(connection, milk) == {
        (two_litres_of_milk, None),
        (half_litre, EARLIER),
    }
    assert table_archive_time(ITEMS, connection, juice) == EARLIER
    assert item_size_rows(connection, juice) == {(one_litre, EARLIER)}


def test_unarchive_in_category_leaves_other_categories_items_archived(
    connection: Connection,
    item_repo: SQLItemRepository,
    milk: UUID,
    two_litres_of_milk: UUID,
    snacks: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Archiving and Deleting: unarchiving restores what was archived with the
    item category itself.
    """
    archive_size(connection, two_litres_of_milk)
    archive_item(connection, milk)
    item_repo.unarchive_in_category(dummy_user, snacks, ARCHIVED_AT)
    assert table_archive_time(ITEMS, connection, milk) == ARCHIVED_AT
    assert item_size_rows(connection, milk) == {(two_litres_of_milk, ARCHIVED_AT)}


def test_unarchive_in_category_leaves_another_users_items_unchanged(
    connection: Connection,
    item_repo: SQLItemRepository,
    alice: World,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Users (Skeleton): each user only ever sees their own data."""
    archive_size(connection, alice.item_size)
    archive_item(connection, alice.item)
    item_repo.unarchive_in_category(dummy_user, alice.item_category, ARCHIVED_AT)
    assert table_archive_time(ITEMS, connection, alice.item) == ARCHIVED_AT
    assert item_size_rows(connection, alice.item) == {(alice.item_size, ARCHIVED_AT)}
