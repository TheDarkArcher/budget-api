"""Tests for the item category business rules, with fake data access."""

from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID

import pytest
from fakes import FakeItemCategoryRepository, FakeTransactionCategoryRepository

from app.core.errors import (
    ArchivedError,
    InvalidReferenceError,
    NoLinkedCategoryError,
    NotFoundError,
)
from app.domain.item_categories import (
    ItemCategory,
    ItemCategoryCriteria,
    ItemCategoryWithLinks,
)
from app.domain.lists import ArchivedFilter, NameSort, RecordPage, SortOrder
from app.domain.references import Reference
from app.domain.transaction_categories import CategoryType, TransactionCategory
from app.services.item_categories import (
    ItemCategoryNameConflictError,
    create_item_category,
    get_item_category,
    list_item_categories,
    update_item_category,
)

# ============================
# |   Helpers and fixtures   |
# ============================


USER_ID = UUID("0192f0c4-0000-7000-8000-000000000001")
OTHER_USER_ID = UUID("0192f0c4-0000-7000-8000-000000000002")
UNKNOWN_ID = UUID("0192f0c4-0000-7000-8000-0000000000ff")
ARCHIVED_AT = datetime(2026, 11, 1, tzinfo=UTC)
CRITERIA = ItemCategoryCriteria(
    q="snack",
    archived=ArchivedFilter.ALL,
    sort=NameSort.NAME,
    order=SortOrder.DESC,
    page=2,
    page_size=10,
    transaction_category_id=UUID("0192f0c4-0000-7000-8000-0000000000aa"),
)


def add_transaction_category(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    name: str,
    user_id: UUID = USER_ID,
    *,
    archived: bool = False,
) -> TransactionCategory:
    category = fake_transaction_category_repo.create(
        user_id, name, CategoryType.EXPENSE
    )
    if archived:
        category = replace(category, archived_at=ARCHIVED_AT)
        fake_transaction_category_repo.transaction_categories[category.id] = (
            user_id,
            category,
        )
    return category


def add_item_category(
    fake_item_category_repo: FakeItemCategoryRepository,
    name: str,
    user_id: UUID = USER_ID,
    *,
    archived: bool = False,
) -> ItemCategory:
    category = fake_item_category_repo.create(user_id, name)
    if archived:
        category = replace(category, archived_at=ARCHIVED_AT)
        fake_item_category_repo.item_categories[category.id] = (user_id, category)
    return category


@pytest.fixture
def groceries(
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> TransactionCategory:
    return add_transaction_category(fake_transaction_category_repo, "Groceries")


# ==============
# |   Create   |
# ==============


def test_create_item_category_stores_an_active_category_linked_as_given(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    groceries: TransactionCategory,
) -> None:
    bills = add_transaction_category(fake_transaction_category_repo, "Bills")
    category = create_item_category(
        fake_item_category_repo,
        fake_transaction_category_repo,
        USER_ID,
        "Snacks",
        [groceries.id, bills.id],
    )
    expected = ItemCategory(id=category.category.id, name="Snacks", archived_at=None)
    assert category == ItemCategoryWithLinks(
        expected,
        (
            Reference(id=bills.id, name="Bills", archived_at=None),
            Reference(id=groceries.id, name="Groceries", archived_at=None),
        ),
    )
    assert fake_item_category_repo.get(USER_ID, category.category.id) == expected


def test_create_item_category_raises_invalid_reference_naming_every_invalid_id(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    groceries: TransactionCategory,
) -> None:
    others = add_transaction_category(
        fake_transaction_category_repo, "Bills", OTHER_USER_ID
    )
    archived = add_transaction_category(
        fake_transaction_category_repo, "Old", archived=True
    )
    with pytest.raises(InvalidReferenceError) as raised:
        create_item_category(
            fake_item_category_repo,
            fake_transaction_category_repo,
            USER_ID,
            "Snacks",
            [groceries.id, UNKNOWN_ID, others.id, archived.id],
        )
    assert raised.value.ids == {UNKNOWN_ID, others.id, archived.id}
    assert fake_item_category_repo.item_categories == {}


def test_create_item_category_raises_invalid_reference_even_if_the_name_is_in_use(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    fake_item_category_repo.create(USER_ID, "Snacks")
    with pytest.raises(InvalidReferenceError):
        create_item_category(
            fake_item_category_repo,
            fake_transaction_category_repo,
            USER_ID,
            "Snacks",
            [UNKNOWN_ID],
        )


def test_create_item_category_raises_no_linked_category_without_one(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    with pytest.raises(NoLinkedCategoryError):
        create_item_category(
            fake_item_category_repo,
            fake_transaction_category_repo,
            USER_ID,
            "Snacks",
            [],
        )
    assert fake_item_category_repo.item_categories == {}


def test_create_item_category_raises_name_conflict_naming_the_category(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    groceries: TransactionCategory,
) -> None:
    existing = fake_item_category_repo.create(USER_ID, "Snacks")
    with pytest.raises(ItemCategoryNameConflictError) as raised:
        create_item_category(
            fake_item_category_repo,
            fake_transaction_category_repo,
            USER_ID,
            "snacks",
            [groceries.id],
        )
    assert raised.value.existing == existing


# ===========
# |   Get   |
# ===========


def test_get_item_category_returns_the_users_category(
    fake_item_category_repo: FakeItemCategoryRepository,
    groceries: TransactionCategory,
) -> None:
    created = fake_item_category_repo.create(USER_ID, "Snacks")
    fake_item_category_repo.set_transaction_categories(
        USER_ID, created.id, [groceries.id]
    )
    assert get_item_category(
        fake_item_category_repo, USER_ID, created.id
    ) == ItemCategoryWithLinks(
        created, (Reference(id=groceries.id, name="Groceries", archived_at=None),)
    )


def test_get_item_category_raises_not_found_for_another_users_category(
    fake_item_category_repo: FakeItemCategoryRepository,
) -> None:
    created = fake_item_category_repo.create(OTHER_USER_ID, "Snacks")
    with pytest.raises(NotFoundError):
        get_item_category(fake_item_category_repo, USER_ID, created.id)


def test_get_item_category_raises_not_found_for_an_unknown_id(
    fake_item_category_repo: FakeItemCategoryRepository,
) -> None:
    with pytest.raises(NotFoundError):
        get_item_category(fake_item_category_repo, USER_ID, UNKNOWN_ID)


# ============
# |   List   |
# ============


def test_list_item_categories_returns_the_repositorys_page_for_the_criteria(
    fake_item_category_repo: FakeItemCategoryRepository,
) -> None:
    category = fake_item_category_repo.create(USER_ID, "Snacks")
    fake_item_category_repo.create(OTHER_USER_ID, "Pantry")
    assert list_item_categories(
        fake_item_category_repo, USER_ID, CRITERIA
    ) == RecordPage([category], 1)
    assert fake_item_category_repo.list_criteria == CRITERIA


# ==============
# |   Update   |
# ==============


def test_update_item_category_renames_the_category_and_replaces_its_links(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    groceries: TransactionCategory,
) -> None:
    bills = add_transaction_category(fake_transaction_category_repo, "Bills")
    category = add_item_category(fake_item_category_repo, "Snacks")
    fake_item_category_repo.set_transaction_categories(
        USER_ID, category.id, [groceries.id]
    )
    renamed = update_item_category(
        fake_item_category_repo,
        fake_transaction_category_repo,
        USER_ID,
        category.id,
        "Treats",
        [bills.id],
    )
    expected = ItemCategory(id=category.id, name="Treats", archived_at=None)
    assert renamed == ItemCategoryWithLinks(
        expected, (Reference(id=bills.id, name="Bills", archived_at=None),)
    )
    assert fake_item_category_repo.get(USER_ID, category.id) == expected


def test_update_item_category_raises_archived_even_if_a_reference_is_invalid(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    category = add_item_category(fake_item_category_repo, "Snacks", archived=True)
    with pytest.raises(ArchivedError):
        update_item_category(
            fake_item_category_repo,
            fake_transaction_category_repo,
            USER_ID,
            category.id,
            "Treats",
            [UNKNOWN_ID],
        )


def test_update_item_category_raises_archived_even_if_the_name_is_in_use(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    groceries: TransactionCategory,
) -> None:
    add_item_category(fake_item_category_repo, "Treats")
    category = add_item_category(fake_item_category_repo, "Snacks", archived=True)
    with pytest.raises(ArchivedError):
        update_item_category(
            fake_item_category_repo,
            fake_transaction_category_repo,
            USER_ID,
            category.id,
            "Treats",
            [groceries.id],
        )


def test_update_item_category_raises_invalid_reference_naming_every_invalid_id(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    groceries: TransactionCategory,
) -> None:
    others = add_transaction_category(
        fake_transaction_category_repo, "Bills", OTHER_USER_ID
    )
    archived = add_transaction_category(
        fake_transaction_category_repo, "Old", archived=True
    )
    category = add_item_category(fake_item_category_repo, "Snacks")
    with pytest.raises(InvalidReferenceError) as raised:
        update_item_category(
            fake_item_category_repo,
            fake_transaction_category_repo,
            USER_ID,
            category.id,
            "Treats",
            [groceries.id, UNKNOWN_ID, others.id, archived.id],
        )
    assert raised.value.ids == {UNKNOWN_ID, others.id, archived.id}
    assert fake_item_category_repo.get(USER_ID, category.id) == category


def test_update_item_category_raises_invalid_reference_even_if_the_name_is_in_use(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    add_item_category(fake_item_category_repo, "Treats")
    category = add_item_category(fake_item_category_repo, "Snacks")
    with pytest.raises(InvalidReferenceError):
        update_item_category(
            fake_item_category_repo,
            fake_transaction_category_repo,
            USER_ID,
            category.id,
            "Treats",
            [UNKNOWN_ID],
        )


def test_update_item_category_raises_no_linked_category_without_one(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    category = add_item_category(fake_item_category_repo, "Snacks")
    with pytest.raises(NoLinkedCategoryError):
        update_item_category(
            fake_item_category_repo,
            fake_transaction_category_repo,
            USER_ID,
            category.id,
            "Treats",
            [],
        )
    assert fake_item_category_repo.get(USER_ID, category.id) == category


def test_update_item_category_raises_name_conflict_naming_the_category(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    groceries: TransactionCategory,
) -> None:
    existing = add_item_category(fake_item_category_repo, "Treats")
    category = add_item_category(fake_item_category_repo, "Snacks")
    with pytest.raises(ItemCategoryNameConflictError) as raised:
        update_item_category(
            fake_item_category_repo,
            fake_transaction_category_repo,
            USER_ID,
            category.id,
            "treats",
            [groceries.id],
        )
    assert raised.value.existing == existing


def test_update_item_category_raises_not_found_for_another_users_category(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    groceries: TransactionCategory,
) -> None:
    category = add_item_category(fake_item_category_repo, "Snacks", OTHER_USER_ID)
    with pytest.raises(NotFoundError):
        update_item_category(
            fake_item_category_repo,
            fake_transaction_category_repo,
            USER_ID,
            category.id,
            "Treats",
            [groceries.id],
        )


def test_update_item_category_raises_not_found_for_an_unknown_id(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    groceries: TransactionCategory,
) -> None:
    with pytest.raises(NotFoundError):
        update_item_category(
            fake_item_category_repo,
            fake_transaction_category_repo,
            USER_ID,
            UNKNOWN_ID,
            "Treats",
            [groceries.id],
        )
