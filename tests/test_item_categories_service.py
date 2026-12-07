"""Tests for the item category business rules, with fake data access."""

from dataclasses import replace
from decimal import Decimal
from uuid import UUID

import pytest
from constants import ARCHIVED_AT, EARLIER
from fakes import (
    OTHER_USER_ID,
    UNKNOWN_ID,
    USER_ID,
    FakeDatabase,
    FakeItemCategoryRepository,
    FakeItemRepository,
    FakeTransactionCategoryRepository,
    Owned,
    OwnedByItem,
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
from app.domain.items import SizeUnit
from app.domain.lists import ArchivedFilter, NameSort, RecordPage, SortOrder
from app.domain.references import Reference
from app.domain.transaction_categories import TransactionCategory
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


CRITERIA = ItemCategoryCriteria(
    q="snack",
    archived=ArchivedFilter.ALL,
    sort=NameSort.NAME,
    order=SortOrder.DESC,
    page=2,
    page_size=10,
    transaction_category_id=UUID("0192f0c4-0000-7000-8000-0000000000aa"),
)


@pytest.fixture
def groceries(fake_database: FakeDatabase) -> TransactionCategory:
    return fake_database.add_transaction_category("Groceries")


# ==============
# |   Create   |
# ==============


def test_create_item_category_stores_an_active_category_linked_as_given(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    groceries: TransactionCategory,
) -> None:
    bills = fake_database.add_transaction_category("Bills")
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
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    groceries: TransactionCategory,
) -> None:
    others = fake_database.add_transaction_category("Bills", OTHER_USER_ID)
    archived = fake_database.add_transaction_category("Old", archived=True)
    with pytest.raises(InvalidReferenceError) as raised:
        create_item_category(
            fake_item_category_repo,
            fake_transaction_category_repo,
            USER_ID,
            "Snacks",
            [groceries.id, UNKNOWN_ID, others.id, archived.id],
        )
    assert raised.value.ids == {UNKNOWN_ID, others.id, archived.id}
    assert fake_database.item_categories == {}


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
    fake_database: FakeDatabase,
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
    assert fake_database.item_categories == {}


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
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    groceries: TransactionCategory,
) -> None:
    bills = fake_database.add_transaction_category("Bills")
    category = fake_database.add_item_category("Snacks")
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
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    category = fake_database.add_item_category("Snacks", archived=True)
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
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    groceries: TransactionCategory,
) -> None:
    fake_database.add_item_category("Treats")
    category = fake_database.add_item_category("Snacks", archived=True)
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
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    groceries: TransactionCategory,
) -> None:
    others = fake_database.add_transaction_category("Bills", OTHER_USER_ID)
    archived = fake_database.add_transaction_category("Old", archived=True)
    category = fake_database.add_item_category("Snacks")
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
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    fake_database.add_item_category("Treats")
    category = fake_database.add_item_category("Snacks")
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
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    category = fake_database.add_item_category("Snacks")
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
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    groceries: TransactionCategory,
) -> None:
    existing = fake_database.add_item_category("Treats")
    category = fake_database.add_item_category("Snacks")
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
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    groceries: TransactionCategory,
) -> None:
    category = fake_database.add_item_category("Snacks", OTHER_USER_ID)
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
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
    groceries: TransactionCategory,
) -> None:
    category = fake_database.add_item_category("Snacks")
    fake_item_category_repo.set_transaction_categories(
        USER_ID, category.id, [groceries.id]
    )
    archived = archive_item_category(
        fake_item_category_repo, fake_item_repo, USER_ID, category.id
    )
    expected = replace(category, archived_at=fake_database.now)
    assert archived == ItemCategoryWithLinks(
        expected, (Reference(id=groceries.id, name="Groceries", archived_at=None),)
    )
    assert fake_item_category_repo.get(USER_ID, category.id) == expected


def test_archive_item_category_archives_active_items_and_sizes_at_its_archive_time(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    category = fake_database.add_item_category("Snacks")
    item = fake_database.add_item(category, "Crisps")
    size = fake_database.add_size(item, Decimal(150), SizeUnit.G)
    archive_item_category(fake_item_category_repo, fake_item_repo, USER_ID, category.id)
    expected_archived_at = fake_database.now
    assert fake_database.items == {
        item.id: Owned(USER_ID, replace(item, archived_at=expected_archived_at))
    }
    assert fake_database.sizes == {
        size.id: OwnedByItem(item.id, replace(size, archived_at=expected_archived_at))
    }


def test_archive_item_category_leaves_other_categories_items_active(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    category = fake_database.add_item_category("Snacks")
    other_category = fake_database.add_item_category("Drinks")
    other_item = fake_database.add_item(other_category, "Cola")
    other_size = fake_database.add_size(other_item, Decimal(2), SizeUnit.L)
    archive_item_category(fake_item_category_repo, fake_item_repo, USER_ID, category.id)
    assert fake_database.items == {other_item.id: Owned(USER_ID, other_item)}
    assert fake_database.sizes == {
        other_size.id: OwnedByItem(other_item.id, other_size)
    }


def test_archive_item_category_leaves_archived_items_and_sizes_with_their_archive_time(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    category = fake_database.add_item_category("Snacks")
    archived_item = fake_database.add_item(category, "Pretzels", archived_at=EARLIER)
    archived_item_size = fake_database.add_size(
        archived_item, Decimal(200), SizeUnit.G, archived_at=EARLIER
    )
    item = fake_database.add_item(category, "Crisps")
    size = fake_database.add_size(item, Decimal(150), SizeUnit.G)
    archived_size = fake_database.add_size(
        item, Decimal(40), SizeUnit.G, archived_at=EARLIER
    )
    archive_item_category(fake_item_category_repo, fake_item_repo, USER_ID, category.id)
    expected_archived_at = fake_database.now
    assert fake_database.items == {
        archived_item.id: Owned(USER_ID, archived_item),
        item.id: Owned(USER_ID, replace(item, archived_at=expected_archived_at)),
    }
    assert fake_database.sizes == {
        archived_item_size.id: OwnedByItem(archived_item.id, archived_item_size),
        size.id: OwnedByItem(item.id, replace(size, archived_at=expected_archived_at)),
        archived_size.id: OwnedByItem(item.id, archived_size),
    }


def test_archive_item_category_leaves_an_archived_category_and_its_items_unchanged(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    category = fake_database.add_item_category("Snacks", archived=True)
    item = fake_database.add_item(category, "Crisps", archived_at=ARCHIVED_AT)
    size = fake_database.add_size(
        item, Decimal(150), SizeUnit.G, archived_at=ARCHIVED_AT
    )
    archived = archive_item_category(
        fake_item_category_repo, fake_item_repo, USER_ID, category.id
    )
    assert archived == ItemCategoryWithLinks(category, ())
    assert fake_item_category_repo.get(USER_ID, category.id) == category
    assert fake_database.items == {item.id: Owned(USER_ID, item)}
    assert fake_database.sizes == {size.id: OwnedByItem(item.id, size)}


def test_archive_item_category_raises_not_found_for_another_users_category(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    category = fake_database.add_item_category("Snacks", OTHER_USER_ID)
    with pytest.raises(NotFoundError):
        archive_item_category(
            fake_item_category_repo, fake_item_repo, USER_ID, category.id
        )
    assert fake_item_category_repo.get(OTHER_USER_ID, category.id) == category


def test_unarchive_item_category_returns_it_with_its_transaction_categories(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
    groceries: TransactionCategory,
) -> None:
    category = fake_database.add_item_category("Snacks")
    fake_item_category_repo.set_transaction_categories(
        USER_ID, category.id, [groceries.id]
    )
    category = fake_database.archive_item_category(category)
    unarchived = unarchive_item_category(
        fake_item_category_repo, fake_item_repo, USER_ID, category.id
    )
    expected = replace(category, archived_at=None)
    assert unarchived == ItemCategoryWithLinks(
        expected, (Reference(id=groceries.id, name="Groceries", archived_at=None),)
    )
    assert fake_item_category_repo.get(USER_ID, category.id) == expected


def test_unarchive_item_category_restores_the_items_and_sizes_archived_with_it(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    category = fake_database.add_item_category("Snacks", archived=True)
    item = fake_database.add_item(category, "Crisps", archived_at=ARCHIVED_AT)
    size = fake_database.add_size(
        item, Decimal(150), SizeUnit.G, archived_at=ARCHIVED_AT
    )
    unarchive_item_category(
        fake_item_category_repo, fake_item_repo, USER_ID, category.id
    )
    assert fake_database.items == {
        item.id: Owned(USER_ID, replace(item, archived_at=None))
    }
    assert fake_database.sizes == {
        size.id: OwnedByItem(item.id, replace(size, archived_at=None))
    }


def test_unarchive_item_category_leaves_items_and_sizes_archived_before_it(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    category = fake_database.add_item_category("Snacks", archived=True)
    item = fake_database.add_item(category, "Crisps", archived_at=ARCHIVED_AT)
    size = fake_database.add_size(
        item, Decimal(150), SizeUnit.G, archived_at=ARCHIVED_AT
    )
    earlier_size = fake_database.add_size(
        item, Decimal(40), SizeUnit.G, archived_at=EARLIER
    )
    earlier_item = fake_database.add_item(category, "Pretzels", archived_at=EARLIER)
    earlier_item_size = fake_database.add_size(
        earlier_item, Decimal(200), SizeUnit.G, archived_at=EARLIER
    )
    unarchive_item_category(
        fake_item_category_repo, fake_item_repo, USER_ID, category.id
    )
    assert fake_database.items == {
        item.id: Owned(USER_ID, replace(item, archived_at=None)),
        earlier_item.id: Owned(USER_ID, earlier_item),
    }
    assert fake_database.sizes == {
        size.id: OwnedByItem(item.id, replace(size, archived_at=None)),
        earlier_size.id: OwnedByItem(item.id, earlier_size),
        earlier_item_size.id: OwnedByItem(earlier_item.id, earlier_item_size),
    }


def test_unarchive_item_category_leaves_an_active_category_unchanged(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    category = fake_database.add_item_category("Snacks")
    item = fake_database.add_item(category, "Crisps", archived_at=EARLIER)
    size = fake_database.add_size(item, Decimal(150), SizeUnit.G, archived_at=EARLIER)
    unarchived = unarchive_item_category(
        fake_item_category_repo, fake_item_repo, USER_ID, category.id
    )
    assert unarchived == ItemCategoryWithLinks(category, ())
    assert fake_item_category_repo.get(USER_ID, category.id) == category
    assert fake_database.items == {item.id: Owned(USER_ID, item)}
    assert fake_database.sizes == {size.id: OwnedByItem(item.id, size)}


def test_unarchive_item_category_raises_not_found_for_another_users_category(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    category = fake_database.add_item_category("Snacks", OTHER_USER_ID, archived=True)
    with pytest.raises(NotFoundError):
        unarchive_item_category(
            fake_item_category_repo, fake_item_repo, USER_ID, category.id
        )
    assert fake_item_category_repo.get(OTHER_USER_ID, category.id) == category


# ==============
# |   Delete   |
# ==============


def test_delete_item_category_removes_the_users_category(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
) -> None:
    category = fake_database.add_item_category("Snacks")
    delete_item_category(fake_item_category_repo, USER_ID, category.id)
    assert fake_database.item_categories == {}


def test_delete_item_category_raises_not_found_for_another_users_category(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
) -> None:
    category = fake_database.add_item_category("Snacks", OTHER_USER_ID)
    with pytest.raises(NotFoundError):
        delete_item_category(fake_item_category_repo, USER_ID, category.id)
    assert fake_database.item_categories == {
        category.id: Owned(OTHER_USER_ID, category)
    }
