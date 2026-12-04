"""Tests for the item category business rules, with fake data access."""

from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fakes import (
    FakeItemCategoryRepository,
    FakeItemRepository,
    FakeTransactionCategoryRepository,
)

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
    archive_item_category,
    create_item_category,
    delete_item_category,
    get_item_category,
    list_item_categories,
    unarchive_item_category,
    update_item_category,
)

# ============================
# |   Helpers and fixtures   |
# ============================


USER_ID = UUID("0192f0c4-0000-7000-8000-000000000001")
OTHER_USER_ID = UUID("0192f0c4-0000-7000-8000-000000000002")
UNKNOWN_ID = UUID("0192f0c4-0000-7000-8000-0000000000ff")
ARCHIVED_AT = datetime(2026, 11, 1, tzinfo=UTC)
EARLIER = datetime(2026, 10, 1, tzinfo=UTC)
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
        category = archive_category(fake_item_category_repo, category, user_id)
    return category


def archive_category(
    fake_item_category_repo: FakeItemCategoryRepository,
    category: ItemCategory,
    user_id: UUID = USER_ID,
) -> ItemCategory:
    archived = replace(category, archived_at=ARCHIVED_AT)
    fake_item_category_repo.item_categories[category.id] = (user_id, archived)
    return archived


def add_item(
    fake_item_repo: FakeItemRepository,
    item_category: ItemCategory,
    archived_at: datetime | None = None,
) -> UUID:
    item_id = uuid4()
    fake_item_repo.items[item_id] = (USER_ID, item_category.id, archived_at)
    return item_id


def add_size(
    fake_item_repo: FakeItemRepository,
    item_id: UUID,
    archived_at: datetime | None = None,
) -> UUID:
    size_id = uuid4()
    fake_item_repo.sizes[size_id] = (item_id, archived_at)
    return size_id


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


# =============================
# |   Archive and unarchive   |
# =============================


def test_archive_item_category_returns_it_with_its_transaction_categories(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
    groceries: TransactionCategory,
) -> None:
    category = add_item_category(fake_item_category_repo, "Snacks")
    fake_item_category_repo.set_transaction_categories(
        USER_ID, category.id, [groceries.id]
    )
    archived = archive_item_category(
        fake_item_category_repo, fake_item_repo, USER_ID, category.id
    )
    expected = replace(category, archived_at=fake_item_category_repo.now)
    assert archived == ItemCategoryWithLinks(
        expected, (Reference(id=groceries.id, name="Groceries", archived_at=None),)
    )
    assert fake_item_category_repo.get(USER_ID, category.id) == expected


def test_archive_item_category_archives_active_items_and_sizes_at_its_archive_time(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    category = add_item_category(fake_item_category_repo, "Snacks")
    item_id = add_item(fake_item_repo, category)
    size_id = add_size(fake_item_repo, item_id)
    archive_item_category(fake_item_category_repo, fake_item_repo, USER_ID, category.id)
    expected_archived_at = fake_item_category_repo.now
    assert fake_item_repo.items == {
        item_id: (USER_ID, category.id, expected_archived_at)
    }
    assert fake_item_repo.sizes == {size_id: (item_id, expected_archived_at)}


def test_archive_item_category_leaves_other_categories_items_active(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    category = add_item_category(fake_item_category_repo, "Snacks")
    other_category = add_item_category(fake_item_category_repo, "Drinks")
    other_item_id = add_item(fake_item_repo, other_category)
    other_size_id = add_size(fake_item_repo, other_item_id)
    archive_item_category(fake_item_category_repo, fake_item_repo, USER_ID, category.id)
    assert fake_item_repo.items == {other_item_id: (USER_ID, other_category.id, None)}
    assert fake_item_repo.sizes == {other_size_id: (other_item_id, None)}


def test_archive_item_category_leaves_archived_items_and_sizes_with_their_archive_time(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    category = add_item_category(fake_item_category_repo, "Snacks")
    archived_item_id = add_item(fake_item_repo, category, EARLIER)
    archived_item_size_id = add_size(fake_item_repo, archived_item_id, EARLIER)
    item_id = add_item(fake_item_repo, category)
    size_id = add_size(fake_item_repo, item_id)
    archived_size_id = add_size(fake_item_repo, item_id, EARLIER)
    archive_item_category(fake_item_category_repo, fake_item_repo, USER_ID, category.id)
    expected_archived_at = fake_item_category_repo.now
    assert fake_item_repo.items == {
        archived_item_id: (USER_ID, category.id, EARLIER),
        item_id: (USER_ID, category.id, expected_archived_at),
    }
    assert fake_item_repo.sizes == {
        archived_item_size_id: (archived_item_id, EARLIER),
        size_id: (item_id, expected_archived_at),
        archived_size_id: (item_id, EARLIER),
    }


def test_archive_item_category_leaves_an_archived_category_and_its_items_unchanged(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    category = add_item_category(fake_item_category_repo, "Snacks", archived=True)
    item_id = add_item(fake_item_repo, category, ARCHIVED_AT)
    size_id = add_size(fake_item_repo, item_id, ARCHIVED_AT)
    archived = archive_item_category(
        fake_item_category_repo, fake_item_repo, USER_ID, category.id
    )
    assert archived == ItemCategoryWithLinks(category, ())
    assert fake_item_category_repo.get(USER_ID, category.id) == category
    assert fake_item_repo.items == {item_id: (USER_ID, category.id, ARCHIVED_AT)}
    assert fake_item_repo.sizes == {size_id: (item_id, ARCHIVED_AT)}


def test_archive_item_category_raises_not_found_for_another_users_category(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    category = add_item_category(fake_item_category_repo, "Snacks", OTHER_USER_ID)
    with pytest.raises(NotFoundError):
        archive_item_category(
            fake_item_category_repo, fake_item_repo, USER_ID, category.id
        )
    assert fake_item_category_repo.get(OTHER_USER_ID, category.id) == category


def test_unarchive_item_category_returns_it_with_its_transaction_categories(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
    groceries: TransactionCategory,
) -> None:
    category = add_item_category(fake_item_category_repo, "Snacks")
    fake_item_category_repo.set_transaction_categories(
        USER_ID, category.id, [groceries.id]
    )
    category = archive_category(fake_item_category_repo, category)
    unarchived = unarchive_item_category(
        fake_item_category_repo, fake_item_repo, USER_ID, category.id
    )
    expected = replace(category, archived_at=None)
    assert unarchived == ItemCategoryWithLinks(
        expected, (Reference(id=groceries.id, name="Groceries", archived_at=None),)
    )
    assert fake_item_category_repo.get(USER_ID, category.id) == expected


def test_unarchive_item_category_restores_the_items_and_sizes_archived_with_it(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    category = add_item_category(fake_item_category_repo, "Snacks", archived=True)
    item_id = add_item(fake_item_repo, category, ARCHIVED_AT)
    size_id = add_size(fake_item_repo, item_id, ARCHIVED_AT)
    unarchive_item_category(
        fake_item_category_repo, fake_item_repo, USER_ID, category.id
    )
    assert fake_item_repo.items == {item_id: (USER_ID, category.id, None)}
    assert fake_item_repo.sizes == {size_id: (item_id, None)}


def test_unarchive_item_category_leaves_items_and_sizes_archived_before_it(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    category = add_item_category(fake_item_category_repo, "Snacks", archived=True)
    item_id = add_item(fake_item_repo, category, ARCHIVED_AT)
    size_id = add_size(fake_item_repo, item_id, ARCHIVED_AT)
    earlier_size_id = add_size(fake_item_repo, item_id, EARLIER)
    earlier_item_id = add_item(fake_item_repo, category, EARLIER)
    earlier_item_size_id = add_size(fake_item_repo, earlier_item_id, EARLIER)
    unarchive_item_category(
        fake_item_category_repo, fake_item_repo, USER_ID, category.id
    )
    assert fake_item_repo.items == {
        item_id: (USER_ID, category.id, None),
        earlier_item_id: (USER_ID, category.id, EARLIER),
    }
    assert fake_item_repo.sizes == {
        size_id: (item_id, None),
        earlier_size_id: (item_id, EARLIER),
        earlier_item_size_id: (earlier_item_id, EARLIER),
    }


def test_unarchive_item_category_leaves_an_active_category_unchanged(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    category = add_item_category(fake_item_category_repo, "Snacks")
    item_id = add_item(fake_item_repo, category, EARLIER)
    size_id = add_size(fake_item_repo, item_id, EARLIER)
    unarchived = unarchive_item_category(
        fake_item_category_repo, fake_item_repo, USER_ID, category.id
    )
    assert unarchived == ItemCategoryWithLinks(category, ())
    assert fake_item_category_repo.get(USER_ID, category.id) == category
    assert fake_item_repo.items == {item_id: (USER_ID, category.id, EARLIER)}
    assert fake_item_repo.sizes == {size_id: (item_id, EARLIER)}


def test_unarchive_item_category_raises_not_found_for_another_users_category(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    category = add_item_category(
        fake_item_category_repo, "Snacks", OTHER_USER_ID, archived=True
    )
    with pytest.raises(NotFoundError):
        unarchive_item_category(
            fake_item_category_repo, fake_item_repo, USER_ID, category.id
        )
    assert fake_item_category_repo.get(OTHER_USER_ID, category.id) == category


# ==============
# |   Delete   |
# ==============


def test_delete_item_category_removes_the_users_category(
    fake_item_category_repo: FakeItemCategoryRepository,
) -> None:
    category = add_item_category(fake_item_category_repo, "Snacks")
    delete_item_category(fake_item_category_repo, USER_ID, category.id)
    assert fake_item_category_repo.item_categories == {}


def test_delete_item_category_raises_not_found_for_another_users_category(
    fake_item_category_repo: FakeItemCategoryRepository,
) -> None:
    category = add_item_category(fake_item_category_repo, "Snacks", OTHER_USER_ID)
    with pytest.raises(NotFoundError):
        delete_item_category(fake_item_category_repo, USER_ID, category.id)
    assert fake_item_category_repo.item_categories == {
        category.id: (OTHER_USER_ID, category)
    }
