"""Tests for the transaction category repository's SQL, against the real database."""

from uuid import UUID

import pytest
from constants import ARCHIVED_AT
from records import (
    archive_category_link,
    archive_transaction_category,
    link_categories,
    transaction_category_link_rows,
)
from sqlalchemy import Connection

from app.repositories.transaction_categories import SQLTransactionCategoryRepository


@pytest.fixture
def transaction_category_repo(
    connection: Connection,
) -> SQLTransactionCategoryRepository:
    return SQLTransactionCategoryRepository(connection)


@pytest.fixture
def linked_groceries(
    connection: Connection, groceries: UUID, snacks: UUID, drinks: UUID
) -> UUID:
    """Groceries with an active link and an archived one."""
    link_categories(connection, groceries, snacks)
    link_categories(connection, groceries, drinks)
    archive_category_link(connection, groceries, drinks)
    return groceries


def test_archive_leaves_the_categorys_links_as_they_are(
    connection: Connection,
    transaction_category_repo: SQLTransactionCategoryRepository,
    linked_groceries: UUID,
    snacks: UUID,
    drinks: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Categories: archiving either category leaves the links between them in
    place.
    """
    transaction_category_repo.archive(dummy_user, linked_groceries)
    assert transaction_category_link_rows(connection, linked_groceries) == {
        (snacks, None),
        (drinks, ARCHIVED_AT),
    }


def test_unarchive_leaves_the_categorys_links_as_they_are(
    connection: Connection,
    transaction_category_repo: SQLTransactionCategoryRepository,
    linked_groceries: UUID,
    snacks: UUID,
    drinks: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Categories: archiving either category leaves the links between them in
    place.
    """
    archive_transaction_category(connection, linked_groceries)
    transaction_category_repo.unarchive(dummy_user, linked_groceries)
    assert transaction_category_link_rows(connection, linked_groceries) == {
        (snacks, None),
        (drinks, ARCHIVED_AT),
    }
