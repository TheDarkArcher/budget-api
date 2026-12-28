"""Tests for the item category repository's SQL, against the real database."""

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

import pytest
from constants import ARCHIVED_AT
from records import (
    World,
    add_line,
    add_transaction,
    add_transaction_category,
    archive_category_link,
    archive_item_category,
    archive_transaction_category,
    item_category_link_rows,
    link_categories,
)
from sql import rows, run, transaction_time, wait_until_blocked
from sqlalchemy import Connection, Engine, tstring

from app.core.errors import InUseError
from app.repositories.item_categories import SQLItemCategoryRepository
from app.repositories.transaction_categories import SQLTransactionCategoryRepository
from app.services import item_categories, transaction_categories

# ============================
# |   Helpers and fixtures   |
# ============================


def create_item_category(
    engine: Engine, user: UUID, transaction_category_ids: Sequence[UUID]
) -> None:
    """Create an item category with the service, in its own database transaction.

    For the lock order tests, which run it in another thread while a second
    connection holds locks. To set up a record, use the helpers in ``records``.
    """
    with engine.begin() as connection:
        item_categories.create_item_category(
            SQLItemCategoryRepository(connection),
            SQLTransactionCategoryRepository(connection),
            user,
            "Snacks",
            transaction_category_ids,
        )


def update_item_category(
    engine: Engine,
    user: UUID,
    item_category: UUID,
    transaction_category_ids: Sequence[UUID],
) -> None:
    """Update an item category with the service, in its own database transaction.

    For the lock order tests, which run it in another thread while a second
    connection holds locks. To set up a record, use the helpers in ``records``.
    """
    with engine.begin() as connection:
        item_categories.update_item_category(
            SQLItemCategoryRepository(connection),
            SQLTransactionCategoryRepository(connection),
            user,
            item_category,
            "Food & Drink",
            transaction_category_ids,
        )


@pytest.fixture
def item_category_repo(connection: Connection) -> SQLItemCategoryRepository:
    return SQLItemCategoryRepository(connection)


@pytest.fixture
def bills(connection: Connection, dummy_user: UUID) -> UUID:
    return add_transaction_category(connection, dummy_user, "Bills")


@pytest.fixture
def linked_snacks(connection: Connection, groceries: UUID, snacks: UUID) -> UUID:
    """Snacks linked to groceries."""
    link_categories(connection, groceries, snacks)
    return snacks


# ===================================
# |   Lock transaction categories   |
# ===================================


def test_creating_an_item_category_locks_transaction_categories_in_id_order(
    engine: Engine, carol: World
) -> None:
    """DESIGN.md Decisions: records of one kind are locked in id order."""
    # The create asks for the later category first, while the earlier one is
    # locked. It must wait for the earlier one without having locked the later.
    with engine.begin() as setup:
        earlier, later = sorted(
            add_transaction_category(setup, carol.user, name)
            for name in ["Bills", "Rent"]
        )
        # An updated row is stored after the others, so without an order the
        # later category would be read, and locked, first.
        run(
            setup,
            tstring(t"""
                UPDATE transaction_categories
                SET name = 'Utilities'
                WHERE id = {earlier}
            """),
        )
    # The executor comes first so that, on a failure, the connections close
    # and release the category's lock before the executor waits for the create.
    with (
        ThreadPoolExecutor(max_workers=1) as executor,
        engine.connect() as locker,
        engine.connect() as watcher,
    ):
        run(
            locker,
            tstring(t"""
                SELECT FROM transaction_categories WHERE id = {earlier} FOR UPDATE
            """),
        )
        creating = executor.submit(
            create_item_category, engine, carol.user, [later, earlier]
        )
        wait_until_blocked(watcher, "%transaction_categor%")
        unlocked = rows(
            watcher,
            tstring(t"""
                SELECT id
                FROM transaction_categories
                WHERE id = {later}
                FOR UPDATE SKIP LOCKED
            """),
        )
        watcher.rollback()
        assert unlocked == {(later,)}
        locker.rollback()
        creating.result(timeout=10)


def test_updating_an_item_category_waits_for_a_linked_transaction_categorys_delete(
    engine: Engine, carol: World
) -> None:
    """DESIGN.md Decisions: a database transaction locks transaction categories before
    item categories and category links.
    """
    # The item category drops its link to a transaction category between the
    # delete's locks on that category and on its links. The update must wait for
    # the category before it locks the link, or the two would deadlock when the
    # delete reaches the link. A transaction uses the category because the delete
    # of an unused one is refused before it reaches the links.
    with engine.begin() as setup:
        rent = add_transaction_category(setup, carol.user, "Rent")
        transaction = add_transaction(
            setup, carol.user, carol.transaction_category, carol.payee
        )
        add_line(setup, transaction, carol.item_size, "3.50")
    # The executor comes first so that, on a failure, the connections close
    # and release the delete's locks before the executor waits for the update.
    with (
        ThreadPoolExecutor(max_workers=1) as executor,
        engine.connect() as deleter,
        engine.connect() as watcher,
    ):
        run(
            deleter,
            tstring(t"""
                SELECT FROM transaction_categories
                WHERE id = {carol.transaction_category}
                FOR UPDATE
            """),
        )
        updating = executor.submit(
            update_item_category, engine, carol.user, carol.item_category, [rent]
        )
        wait_until_blocked(watcher, "%transaction_categories%")
        with pytest.raises(InUseError):
            transaction_categories.delete_transaction_category(
                SQLTransactionCategoryRepository(deleter),
                carol.user,
                carol.transaction_category,
            )
        deleter.rollback()
        updating.result(timeout=10)


def test_updating_an_item_category_waits_for_any_transaction_categorys_delete(
    engine: Engine, carol: World
) -> None:
    """DESIGN.md Decisions: a database transaction locks transaction categories before
    item categories and category links.
    """
    # The update doesn't use the category being deleted, but must still wait for
    # it. A concurrent edit could link the item category to any of the user's
    # transaction categories after the update has chosen which ones to lock.
    with engine.begin() as setup:
        rent = add_transaction_category(setup, carol.user, "Rent")
    # The executor comes first so that, on a failure, the connections close
    # and release the delete's locks before the executor waits for the update.
    with (
        ThreadPoolExecutor(max_workers=1) as executor,
        engine.connect() as deleter,
        engine.connect() as watcher,
    ):
        transaction_categories.delete_transaction_category(
            SQLTransactionCategoryRepository(deleter), carol.user, rent
        )
        updating = executor.submit(
            update_item_category,
            engine,
            carol.user,
            carol.item_category,
            [carol.transaction_category],
        )
        wait_until_blocked(watcher, "%FROM transaction_categories%")
        deleter.commit()
        updating.result(timeout=10)


# ==================================
# |   Set transaction categories   |
# ==================================


def test_set_transaction_categories_archives_the_links_it_is_not_given(
    connection: Connection,
    item_category_repo: SQLItemCategoryRepository,
    groceries: UUID,
    bills: UUID,
    linked_snacks: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Decisions: an edit to an item category archives a link it removes,
    rather than deleting it.
    """
    link_categories(connection, bills, linked_snacks)
    item_category_repo.set_transaction_categories(
        dummy_user, linked_snacks, [groceries]
    )
    assert item_category_link_rows(connection, linked_snacks) == {
        (groceries, None),
        (bills, transaction_time(connection)),
    }


def test_set_transaction_categories_adds_links_to_new_transaction_categories(
    connection: Connection,
    item_category_repo: SQLItemCategoryRepository,
    groceries: UUID,
    bills: UUID,
    linked_snacks: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Lookup Resources: a PUT updates the entire record, including the links
    it owns.
    """
    assert item_category_link_rows(connection, linked_snacks) == {(groceries, None)}
    item_category_repo.set_transaction_categories(
        dummy_user, linked_snacks, [groceries, bills]
    )
    assert item_category_link_rows(connection, linked_snacks) == {
        (groceries, None),
        (bills, None),
    }


def test_set_transaction_categories_unarchives_a_link_it_is_given_again(
    connection: Connection,
    item_category_repo: SQLItemCategoryRepository,
    groceries: UUID,
    bills: UUID,
    linked_snacks: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Decisions: an edit to an item category unarchives a link if it adds it
    back.
    """
    link_categories(connection, bills, linked_snacks)
    archive_category_link(connection, bills, linked_snacks)
    item_category_repo.set_transaction_categories(
        dummy_user, linked_snacks, [groceries, bills]
    )
    assert item_category_link_rows(connection, linked_snacks) == {
        (groceries, None),
        (bills, None),
    }


def test_set_transaction_categories_leaves_links_to_archived_transaction_categories(
    connection: Connection,
    item_category_repo: SQLItemCategoryRepository,
    groceries: UUID,
    bills: UUID,
    linked_snacks: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Lookup Resources: links to archived transaction categories can't be
    changed by a PUT and stay in place.
    """
    rent = add_transaction_category(connection, dummy_user, "Rent")
    link_categories(connection, bills, linked_snacks)
    link_categories(connection, rent, linked_snacks)
    archive_category_link(connection, rent, linked_snacks)
    archive_transaction_category(connection, bills)
    archive_transaction_category(connection, rent)
    item_category_repo.set_transaction_categories(
        dummy_user, linked_snacks, [groceries]
    )
    assert item_category_link_rows(connection, linked_snacks) == {
        (groceries, None),
        (bills, None),
        (rent, ARCHIVED_AT),
    }


def test_set_transaction_categories_leaves_another_users_item_category_unchanged(
    connection: Connection,
    item_category_repo: SQLItemCategoryRepository,
    alice: World,
    groceries: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Users (Skeleton): each user only ever sees their own data."""
    item_category_repo.set_transaction_categories(
        dummy_user, alice.item_category, [groceries]
    )
    assert item_category_link_rows(connection, alice.item_category) == {
        (alice.transaction_category, None)
    }


# =============================
# |   Archive and unarchive   |
# =============================


def test_archive_leaves_the_categorys_links_as_they_are(
    connection: Connection,
    item_category_repo: SQLItemCategoryRepository,
    groceries: UUID,
    bills: UUID,
    linked_snacks: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Categories: archiving either category leaves the links between them in
    place.
    """
    link_categories(connection, bills, linked_snacks)
    archive_category_link(connection, bills, linked_snacks)
    item_category_repo.archive(dummy_user, linked_snacks)
    assert item_category_link_rows(connection, linked_snacks) == {
        (groceries, None),
        (bills, ARCHIVED_AT),
    }


def test_unarchive_leaves_the_categorys_links_as_they_are(
    connection: Connection,
    item_category_repo: SQLItemCategoryRepository,
    groceries: UUID,
    bills: UUID,
    linked_snacks: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Categories: archiving either category leaves the links between them in
    place.
    """
    link_categories(connection, bills, linked_snacks)
    archive_category_link(connection, bills, linked_snacks)
    archive_item_category(connection, linked_snacks)
    item_category_repo.unarchive(dummy_user, linked_snacks)
    assert item_category_link_rows(connection, linked_snacks) == {
        (groceries, None),
        (bills, ARCHIVED_AT),
    }
