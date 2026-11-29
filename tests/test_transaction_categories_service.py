"""Tests for the transaction category business rules, with fake data access."""

from uuid import UUID

import pytest
from fakes import FakeTransactionCategoryRepository

from app.core.errors import NotFoundError
from app.core.list_options import ArchivedFilter, NameSort, SortOrder
from app.repositories.lists import RecordPage
from app.repositories.transaction_categories import (
    CategoryType,
    TransactionCategory,
    TransactionCategoryCriteria,
)
from app.services.transaction_categories import (
    TransactionCategoryNameConflictError,
    create_transaction_category,
    get_transaction_category,
    list_transaction_categories,
)

# ============================
# |   Helpers and fixtures   |
# ============================


USER_ID = UUID("0192f0c4-0000-7000-8000-000000000001")
OTHER_USER_ID = UUID("0192f0c4-0000-7000-8000-000000000002")
UNKNOWN_ID = UUID("0192f0c4-0000-7000-8000-0000000000ff")
CRITERIA = TransactionCategoryCriteria(
    q="gift",
    archived=ArchivedFilter.ALL,
    sort=NameSort.NAME,
    order=SortOrder.DESC,
    page=2,
    page_size=10,
    category_type=CategoryType.INCOME,
)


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
