"""Tests for the transaction category business rules, with fake data access."""

from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID

import pytest
from fakes import FakeTransactionCategoryRepository

from app.core.errors import ArchivedError, NotFoundError
from app.core.list_options import ArchivedFilter, NameSort, SortOrder
from app.repositories.lists import RecordPage
from app.repositories.transaction_categories import (
    CategoryType,
    TransactionCategory,
    TransactionCategoryCriteria,
)
from app.services.transaction_categories import (
    TransactionCategoryNameConflictError,
    archive_transaction_category,
    create_transaction_category,
    delete_transaction_category,
    get_transaction_category,
    list_transaction_categories,
    unarchive_transaction_category,
    update_transaction_category,
)

# ============================
# |   Helpers and fixtures   |
# ============================


USER_ID = UUID("0192f0c4-0000-7000-8000-000000000001")
OTHER_USER_ID = UUID("0192f0c4-0000-7000-8000-000000000002")
UNKNOWN_ID = UUID("0192f0c4-0000-7000-8000-0000000000ff")
ARCHIVED_AT = datetime(2026, 11, 1, tzinfo=UTC)
CRITERIA = TransactionCategoryCriteria(
    q="gift",
    archived=ArchivedFilter.ALL,
    sort=NameSort.NAME,
    order=SortOrder.DESC,
    page=2,
    page_size=10,
    category_type=CategoryType.INCOME,
)


def archive(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    category: TransactionCategory,
) -> TransactionCategory:
    owner, _ = fake_transaction_category_repo.transaction_categories[category.id]
    archived = replace(category, archived_at=ARCHIVED_AT)
    fake_transaction_category_repo.transaction_categories[category.id] = (
        owner,
        archived,
    )
    return archived


# ==============
# |   Create   |
# ==============


def test_create_transaction_category_stores_an_active_category_for_the_user(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    category = create_transaction_category(
        fake_transaction_category_repo, USER_ID, "Gifts", CategoryType.INCOME
    )
    assert fake_transaction_category_repo.transaction_categories == {
        category.id: (
            USER_ID,
            TransactionCategory(
                id=category.id,
                name="Gifts",
                type=CategoryType.INCOME,
                archived_at=None,
            ),
        )
    }


def test_create_transaction_category_raises_name_conflict_naming_the_category(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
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


def test_get_transaction_category_returns_the_users_category(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    created = fake_transaction_category_repo.create(
        USER_ID, "Gifts", CategoryType.EXPENSE
    )
    assert (
        get_transaction_category(fake_transaction_category_repo, USER_ID, created.id)
        == created
    )


def test_get_transaction_category_raises_not_found_for_another_users_category(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    created = fake_transaction_category_repo.create(
        OTHER_USER_ID, "Gifts", CategoryType.EXPENSE
    )
    with pytest.raises(NotFoundError):
        get_transaction_category(fake_transaction_category_repo, USER_ID, created.id)


def test_get_transaction_category_raises_not_found_for_an_unknown_id(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    with pytest.raises(NotFoundError):
        get_transaction_category(fake_transaction_category_repo, USER_ID, UNKNOWN_ID)


# ============
# |   List   |
# ============


def test_list_transaction_categories_returns_the_repositorys_page_for_the_criteria(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    category = fake_transaction_category_repo.create(
        USER_ID, "Gifts", CategoryType.INCOME
    )
    fake_transaction_category_repo.create(OTHER_USER_ID, "Salary", CategoryType.INCOME)
    assert list_transaction_categories(
        fake_transaction_category_repo, USER_ID, CRITERIA
    ) == RecordPage([category], 1)
    assert fake_transaction_category_repo.list_criteria == CRITERIA


# ==============
# |   Update   |
# ==============


def test_update_transaction_category_renames_the_users_category(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    category = fake_transaction_category_repo.create(
        USER_ID, "Gifts", CategoryType.INCOME
    )
    renamed = update_transaction_category(
        fake_transaction_category_repo, USER_ID, category.id, "Presents"
    )
    assert renamed == replace(category, name="Presents")
    assert fake_transaction_category_repo.transaction_categories == {
        category.id: (USER_ID, renamed)
    }


def test_update_transaction_category_raises_not_found_for_another_users_category(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    category = fake_transaction_category_repo.create(
        OTHER_USER_ID, "Gifts", CategoryType.EXPENSE
    )
    with pytest.raises(NotFoundError):
        update_transaction_category(
            fake_transaction_category_repo, USER_ID, category.id, "Presents"
        )


def test_update_transaction_category_raises_archived_even_if_the_name_is_used(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    fake_transaction_category_repo.create(USER_ID, "Salary", CategoryType.INCOME)
    category = archive(
        fake_transaction_category_repo,
        fake_transaction_category_repo.create(USER_ID, "Gifts", CategoryType.EXPENSE),
    )
    with pytest.raises(ArchivedError):
        update_transaction_category(
            fake_transaction_category_repo, USER_ID, category.id, "Salary"
        )


def test_update_transaction_category_raises_name_conflict_naming_the_category(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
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


# =============================
# |   Archive and unarchive   |
# =============================


def test_archive_transaction_category_archives_the_users_category(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    category = fake_transaction_category_repo.create(
        USER_ID, "Gifts", CategoryType.EXPENSE
    )
    archived = archive_transaction_category(
        fake_transaction_category_repo, USER_ID, category.id
    )
    assert archived == replace(category, archived_at=fake_transaction_category_repo.now)
    assert fake_transaction_category_repo.transaction_categories == {
        category.id: (USER_ID, archived)
    }


def test_archive_transaction_category_leaves_an_archived_category_unchanged(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    category = archive(
        fake_transaction_category_repo,
        fake_transaction_category_repo.create(USER_ID, "Gifts", CategoryType.EXPENSE),
    )
    assert (
        archive_transaction_category(
            fake_transaction_category_repo, USER_ID, category.id
        )
        == category
    )
    assert fake_transaction_category_repo.transaction_categories == {
        category.id: (USER_ID, category)
    }


def test_archive_transaction_category_raises_not_found_for_another_users_category(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    category = fake_transaction_category_repo.create(
        OTHER_USER_ID, "Gifts", CategoryType.EXPENSE
    )
    with pytest.raises(NotFoundError):
        archive_transaction_category(
            fake_transaction_category_repo, USER_ID, category.id
        )


def test_unarchive_transaction_category_unarchives_the_users_category(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    category = archive(
        fake_transaction_category_repo,
        fake_transaction_category_repo.create(USER_ID, "Gifts", CategoryType.EXPENSE),
    )
    unarchived = unarchive_transaction_category(
        fake_transaction_category_repo, USER_ID, category.id
    )
    assert unarchived == replace(category, archived_at=None)
    assert fake_transaction_category_repo.transaction_categories == {
        category.id: (USER_ID, unarchived)
    }


def test_unarchive_transaction_category_leaves_an_active_category_unchanged(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    category = fake_transaction_category_repo.create(
        USER_ID, "Gifts", CategoryType.EXPENSE
    )
    assert (
        unarchive_transaction_category(
            fake_transaction_category_repo, USER_ID, category.id
        )
        == category
    )
    assert fake_transaction_category_repo.transaction_categories == {
        category.id: (USER_ID, category)
    }


def test_unarchive_transaction_category_raises_not_found_for_another_users_category(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    category = archive(
        fake_transaction_category_repo,
        fake_transaction_category_repo.create(
            OTHER_USER_ID, "Gifts", CategoryType.EXPENSE
        ),
    )
    with pytest.raises(NotFoundError):
        unarchive_transaction_category(
            fake_transaction_category_repo, USER_ID, category.id
        )


# ==============
# |   Delete   |
# ==============


def test_delete_transaction_category_removes_the_users_category(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    category = fake_transaction_category_repo.create(
        USER_ID, "Gifts", CategoryType.EXPENSE
    )
    delete_transaction_category(fake_transaction_category_repo, USER_ID, category.id)
    assert fake_transaction_category_repo.transaction_categories == {}


def test_delete_transaction_category_raises_not_found_for_another_users_category(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    category = fake_transaction_category_repo.create(
        OTHER_USER_ID, "Gifts", CategoryType.EXPENSE
    )
    with pytest.raises(NotFoundError):
        delete_transaction_category(
            fake_transaction_category_repo, USER_ID, category.id
        )
    assert fake_transaction_category_repo.transaction_categories == {
        category.id: (OTHER_USER_ID, category)
    }
