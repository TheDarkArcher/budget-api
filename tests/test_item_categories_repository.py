"""Tests for the item category repository's SQL, against the real database."""

from uuid import UUID

import pytest
from constants import ARCHIVED_AT
from records import (
    World,
    add_transaction_category,
    archive_category_link,
    archive_item_category,
    archive_transaction_category,
    item_category_link_rows,
    link_categories,
)
from sql import transaction_time
from sqlalchemy import Connection

from app.repositories.item_categories import SQLItemCategoryRepository

# ============================
# |   Helpers and fixtures   |
# ============================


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
