"""Tests for the transaction category business rules, with fake data access."""

from dataclasses import replace

import pytest
from fakes import (
    UNKNOWN_ID,
    USER_ID,
    FakeDatabase,
    FakeTransactionCategoryRepository,
    Owned,
)

from app.core.errors import ArchivedError, NotFoundError
from app.domain.transaction_categories import (
    CategoryType,
)
from app.services.transaction_categories import (
    TransactionCategoryNameConflictError,
    archive_transaction_category,
    create_transaction_category,
    delete_transaction_category,
    get_transaction_category,
    unarchive_transaction_category,
    update_transaction_category,
)

# ==============
# |   Create   |
# ==============


def test_create_transaction_category_raises_name_conflict_naming_the_category(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    """DESIGN.md Errors: /problems/name-conflict carries existing, the clashing
    record.
    """
    existing = fake_transaction_category_repo.create(
        USER_ID, "Gifts", CategoryType.EXPENSE
    )
    with pytest.raises(TransactionCategoryNameConflictError) as raised:
        create_transaction_category(
            fake_transaction_category_repo, USER_ID, "gifts", CategoryType.INCOME
        )
    assert raised.value.existing == existing


# ===========
# |   Get   |
# ===========


def test_get_transaction_category_raises_not_found_for_an_unknown_id(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    """DESIGN.md Status Codes: 404 for not found."""
    with pytest.raises(NotFoundError):
        get_transaction_category(fake_transaction_category_repo, USER_ID, UNKNOWN_ID)


# ==============
# |   Update   |
# ==============


def test_update_transaction_category_raises_not_found_for_an_unknown_id(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    """DESIGN.md Status Codes: 404 for not found."""
    with pytest.raises(NotFoundError):
        update_transaction_category(
            fake_transaction_category_repo, USER_ID, UNKNOWN_ID, "Presents"
        )


def test_update_transaction_category_raises_archived_even_if_the_name_is_used(
    fake_database: FakeDatabase,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    """DESIGN.md Errors: editing an archived record comes before name conflicts in the
    error order.
    """
    fake_transaction_category_repo.create(USER_ID, "Salary", CategoryType.INCOME)
    category = fake_database.archive_transaction_category(
        fake_transaction_category_repo.create(USER_ID, "Gifts", CategoryType.EXPENSE),
    )
    with pytest.raises(ArchivedError):
        update_transaction_category(
            fake_transaction_category_repo, USER_ID, category.id, "Salary"
        )


def test_update_transaction_category_raises_name_conflict_naming_the_category(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    """DESIGN.md Errors: /problems/name-conflict carries existing, the clashing
    record.
    """
    existing = fake_transaction_category_repo.create(
        USER_ID, "Salary", CategoryType.INCOME
    )
    category = fake_transaction_category_repo.create(
        USER_ID, "Gifts", CategoryType.EXPENSE
    )
    with pytest.raises(TransactionCategoryNameConflictError) as raised:
        update_transaction_category(
            fake_transaction_category_repo, USER_ID, category.id, "salary"
        )
    assert raised.value.existing == existing


# ==============
# |   Delete   |
# ==============


def test_delete_transaction_category_raises_not_found_for_an_unknown_id(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    """DESIGN.md Status Codes: 404 for not found."""
    with pytest.raises(NotFoundError):
        delete_transaction_category(fake_transaction_category_repo, USER_ID, UNKNOWN_ID)


# =============================
# |   Archive and unarchive   |
# =============================


def test_archive_transaction_category_archives_the_users_category(
    fake_database: FakeDatabase,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    """DESIGN.md Archiving and Deleting: transaction categories can be archived and
    unarchived.
    """
    category = fake_transaction_category_repo.create(
        USER_ID, "Gifts", CategoryType.EXPENSE
    )
    archive_transaction_category(fake_transaction_category_repo, USER_ID, category.id)
    expected = replace(category, archived_at=fake_database.now)
    assert fake_database.transaction_categories == {
        category.id: Owned(USER_ID, expected)
    }


def test_archive_transaction_category_leaves_an_archived_category_unchanged(
    fake_database: FakeDatabase,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    """DESIGN.md Lookup Resources: archiving an archived record changes nothing."""
    category = fake_database.archive_transaction_category(
        fake_transaction_category_repo.create(USER_ID, "Gifts", CategoryType.EXPENSE),
    )
    archive_transaction_category(fake_transaction_category_repo, USER_ID, category.id)
    assert fake_database.transaction_categories == {
        category.id: Owned(USER_ID, category)
    }


def test_archive_transaction_category_returns_an_archived_category_unchanged(
    fake_database: FakeDatabase,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    """DESIGN.md Lookup Resources: archiving returns the record."""
    category = fake_database.archive_transaction_category(
        fake_transaction_category_repo.create(USER_ID, "Gifts", CategoryType.EXPENSE),
    )
    assert (
        archive_transaction_category(
            fake_transaction_category_repo, USER_ID, category.id
        )
        == category
    )


def test_archive_transaction_category_raises_not_found_for_an_unknown_id(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    """DESIGN.md Status Codes: 404 for not found."""
    with pytest.raises(NotFoundError):
        archive_transaction_category(
            fake_transaction_category_repo, USER_ID, UNKNOWN_ID
        )


def test_unarchive_transaction_category_unarchives_the_users_category(
    fake_database: FakeDatabase,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    """DESIGN.md Archiving and Deleting: transaction categories can be archived and
    unarchived.
    """
    category = fake_database.archive_transaction_category(
        fake_transaction_category_repo.create(USER_ID, "Gifts", CategoryType.EXPENSE),
    )
    unarchive_transaction_category(fake_transaction_category_repo, USER_ID, category.id)
    expected = replace(category, archived_at=None)
    assert fake_database.transaction_categories == {
        category.id: Owned(USER_ID, expected)
    }


def test_unarchive_transaction_category_leaves_an_active_category_unchanged(
    fake_database: FakeDatabase,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    """DESIGN.md Lookup Resources: unarchiving an active record changes nothing."""
    category = fake_transaction_category_repo.create(
        USER_ID, "Gifts", CategoryType.EXPENSE
    )
    unarchive_transaction_category(fake_transaction_category_repo, USER_ID, category.id)
    assert fake_database.transaction_categories == {
        category.id: Owned(USER_ID, category)
    }


def test_unarchive_transaction_category_returns_an_active_category_unchanged(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    """DESIGN.md Lookup Resources: unarchiving returns the record."""
    category = fake_transaction_category_repo.create(
        USER_ID, "Gifts", CategoryType.EXPENSE
    )
    assert (
        unarchive_transaction_category(
            fake_transaction_category_repo, USER_ID, category.id
        )
        == category
    )


def test_unarchive_transaction_category_raises_not_found_for_an_unknown_id(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    """DESIGN.md Status Codes: 404 for not found."""
    with pytest.raises(NotFoundError):
        unarchive_transaction_category(
            fake_transaction_category_repo, USER_ID, UNKNOWN_ID
        )
