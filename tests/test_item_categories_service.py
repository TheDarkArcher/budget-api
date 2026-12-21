"""Tests for the item category business rules, with fake data access."""

from dataclasses import replace
from decimal import Decimal

import pytest
from constants import ARCHIVED_AT, EARLIER
from fakes import (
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
    ItemCategoryWithLinks,
)
from app.domain.items import SizeUnit
from app.domain.references import Reference
from app.domain.transaction_categories import TransactionCategory
from app.services.item_categories import (
    ItemCategoryNameConflictError,
    archive_item_category,
    create_item_category,
    delete_item_category,
    get_item_category,
    unarchive_item_category,
    update_item_category,
)

# ============================
# |   Helpers and fixtures   |
# ============================


@pytest.fixture
def shopping(fake_database: FakeDatabase) -> TransactionCategory:
    return fake_database.add_transaction_category("Shopping")


# ==============
# |   Create   |
# ==============


def test_create_item_category_raises_invalid_reference_naming_every_invalid_id(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    shopping: TransactionCategory,
) -> None:
    """DESIGN.md Errors: /problems/invalid-reference is used for an unknown or archived
    id in a request body.
    """
    archived = fake_database.add_transaction_category("Old", archived=True)
    with pytest.raises(InvalidReferenceError) as raised:
        create_item_category(
            fake_item_category_repo,
            fake_transaction_category_repo,
            USER_ID,
            "Snacks",
            [shopping.id, UNKNOWN_ID, archived.id],
        )
    assert raised.value.ids == {UNKNOWN_ID, archived.id}


def test_create_item_category_raises_invalid_reference_even_if_the_name_is_in_use(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    """DESIGN.md Errors: references come before name conflicts in the error order."""
    fake_item_category_repo.create(USER_ID, "Sweets")
    with pytest.raises(InvalidReferenceError):
        create_item_category(
            fake_item_category_repo,
            fake_transaction_category_repo,
            USER_ID,
            "Sweets",
            [UNKNOWN_ID],
        )


def test_create_item_category_raises_no_linked_category_without_one(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    """DESIGN.md Categories: an item category is created with at least one linked
    transaction category.
    """
    with pytest.raises(NoLinkedCategoryError):
        create_item_category(
            fake_item_category_repo,
            fake_transaction_category_repo,
            USER_ID,
            "Snacks",
            [],
        )


def test_create_item_category_raises_name_conflict_naming_the_category(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    shopping: TransactionCategory,
) -> None:
    """DESIGN.md Errors: /problems/name-conflict carries existing, the clashing
    record.
    """
    existing = fake_item_category_repo.create(USER_ID, "Sweets")
    with pytest.raises(ItemCategoryNameConflictError) as raised:
        create_item_category(
            fake_item_category_repo,
            fake_transaction_category_repo,
            USER_ID,
            "sweets",
            [shopping.id],
        )
    assert raised.value.existing == existing


# ===========
# |   Get   |
# ===========


def test_get_item_category_returns_the_users_category(
    fake_item_category_repo: FakeItemCategoryRepository,
    shopping: TransactionCategory,
) -> None:
    """DESIGN.md Lookup Resources: item categories return their linked
    transactionCategories.
    """
    created = fake_item_category_repo.create(USER_ID, "Snacks")
    fake_item_category_repo.set_transaction_categories(
        USER_ID, created.id, [shopping.id]
    )
    assert get_item_category(
        fake_item_category_repo, USER_ID, created.id
    ) == ItemCategoryWithLinks(
        created, (Reference(id=shopping.id, name="Shopping", archived_at=None),)
    )


def test_get_item_category_raises_not_found_for_an_unknown_id(
    fake_item_category_repo: FakeItemCategoryRepository,
) -> None:
    """DESIGN.md Status Codes: 404 for not found."""
    with pytest.raises(NotFoundError):
        get_item_category(fake_item_category_repo, USER_ID, UNKNOWN_ID)


# ==============
# |   Update   |
# ==============


def test_update_item_category_returns_the_category_with_its_new_values(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    shopping: TransactionCategory,
) -> None:
    """DESIGN.md Lookup Resources: PUT returns the whole item category, with its linked
    transactionCategories.
    """
    bills = fake_database.add_transaction_category("Bills")
    category = fake_database.add_item_category("Sweets")
    fake_item_category_repo.set_transaction_categories(
        USER_ID, category.id, [shopping.id]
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


def test_update_item_category_raises_archived_even_if_a_reference_is_invalid(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    """DESIGN.md Errors: editing an archived record comes before references in the error
    order.
    """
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
    shopping: TransactionCategory,
) -> None:
    """DESIGN.md Errors: editing an archived record comes before name conflicts in the
    error order.
    """
    fake_database.add_item_category("Treats")
    category = fake_database.add_item_category("Sweets", archived=True)
    with pytest.raises(ArchivedError):
        update_item_category(
            fake_item_category_repo,
            fake_transaction_category_repo,
            USER_ID,
            category.id,
            "Treats",
            [shopping.id],
        )


def test_update_item_category_raises_invalid_reference_naming_every_invalid_id(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    shopping: TransactionCategory,
) -> None:
    """DESIGN.md Errors: /problems/invalid-reference is used for an unknown or archived
    id in a request body.
    """
    archived = fake_database.add_transaction_category("Old", archived=True)
    category = fake_database.add_item_category("Snacks")
    with pytest.raises(InvalidReferenceError) as raised:
        update_item_category(
            fake_item_category_repo,
            fake_transaction_category_repo,
            USER_ID,
            category.id,
            "Treats",
            [shopping.id, UNKNOWN_ID, archived.id],
        )
    assert raised.value.ids == {UNKNOWN_ID, archived.id}


def test_update_item_category_raises_invalid_reference_even_if_the_name_is_in_use(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    """DESIGN.md Errors: references come before name conflicts in the error order."""
    fake_database.add_item_category("Treats")
    category = fake_database.add_item_category("Sweets")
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
    """DESIGN.md Categories: an item category is saved with at least one linked
    transaction category.
    """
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


def test_update_item_category_raises_name_conflict_naming_the_category(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    shopping: TransactionCategory,
) -> None:
    """DESIGN.md Errors: /problems/name-conflict carries existing, the clashing
    record.
    """
    existing = fake_database.add_item_category("Treats")
    category = fake_database.add_item_category("Sweets")
    with pytest.raises(ItemCategoryNameConflictError) as raised:
        update_item_category(
            fake_item_category_repo,
            fake_transaction_category_repo,
            USER_ID,
            category.id,
            "treats",
            [shopping.id],
        )
    assert raised.value.existing == existing


def test_update_item_category_raises_not_found_for_an_unknown_id(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    shopping: TransactionCategory,
) -> None:
    """DESIGN.md Status Codes: 404 for not found."""
    with pytest.raises(NotFoundError):
        update_item_category(
            fake_item_category_repo,
            fake_transaction_category_repo,
            USER_ID,
            UNKNOWN_ID,
            "Treats",
            [shopping.id],
        )


# ==============
# |   Delete   |
# ==============


def test_delete_item_category_raises_not_found_for_an_unknown_id(
    fake_item_category_repo: FakeItemCategoryRepository,
) -> None:
    """DESIGN.md Status Codes: 404 for not found."""
    with pytest.raises(NotFoundError):
        delete_item_category(fake_item_category_repo, USER_ID, UNKNOWN_ID)


# =============================
# |   Archive and unarchive   |
# =============================


def test_archive_item_category_returns_it_with_its_transaction_categories(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
    shopping: TransactionCategory,
) -> None:
    """DESIGN.md Lookup Resources: archiving returns the whole item category, with its
    linked transactionCategories.
    """
    category = fake_database.add_item_category("Snacks")
    fake_item_category_repo.set_transaction_categories(
        USER_ID, category.id, [shopping.id]
    )
    archived = archive_item_category(
        fake_item_category_repo, fake_item_repo, USER_ID, category.id
    )
    expected = replace(category, archived_at=fake_database.now)
    assert archived == ItemCategoryWithLinks(
        expected, (Reference(id=shopping.id, name="Shopping", archived_at=None),)
    )


def test_archive_item_category_archives_the_users_category(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    """DESIGN.md Archiving and Deleting: item categories can be archived and
    unarchived.
    """
    category = fake_database.add_item_category("Snacks")
    archive_item_category(fake_item_category_repo, fake_item_repo, USER_ID, category.id)
    expected = replace(category, archived_at=fake_database.now)
    assert fake_item_category_repo.get(USER_ID, category.id) == expected


def test_archive_item_category_archives_active_items_and_sizes_at_its_archive_time(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    """DESIGN.md Archiving and Deleting: archiving cascades from item categories to
    items to item sizes, at the archive time of the record that started it.
    """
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


def test_archive_item_category_leaves_an_archived_category_and_its_items_unchanged(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    """DESIGN.md Lookup Resources: archiving an archived record changes nothing."""
    category = fake_database.add_item_category("Snacks", archived=True)
    item = fake_database.add_item(category, "Crisps", archived_at=ARCHIVED_AT)
    size = fake_database.add_size(
        item, Decimal(150), SizeUnit.G, archived_at=ARCHIVED_AT
    )
    archive_item_category(fake_item_category_repo, fake_item_repo, USER_ID, category.id)
    assert fake_item_category_repo.get(USER_ID, category.id) == category
    assert fake_database.items == {item.id: Owned(USER_ID, item)}
    assert fake_database.sizes == {size.id: OwnedByItem(item.id, size)}


def test_archive_item_category_returns_an_archived_category_unchanged(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    """DESIGN.md Lookup Resources: archiving returns the record."""
    category = fake_database.add_item_category("Snacks", archived=True)
    archived = archive_item_category(
        fake_item_category_repo, fake_item_repo, USER_ID, category.id
    )
    assert archived == ItemCategoryWithLinks(category, ())


def test_archive_item_category_raises_not_found_for_an_unknown_id(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    """DESIGN.md Status Codes: 404 for not found."""
    with pytest.raises(NotFoundError):
        archive_item_category(
            fake_item_category_repo, fake_item_repo, USER_ID, UNKNOWN_ID
        )


def test_unarchive_item_category_returns_it_with_its_transaction_categories(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
    shopping: TransactionCategory,
) -> None:
    """DESIGN.md Lookup Resources: unarchiving returns the whole item category, with its
    linked transactionCategories.
    """
    category = fake_database.add_item_category("Snacks")
    fake_item_category_repo.set_transaction_categories(
        USER_ID, category.id, [shopping.id]
    )
    category = fake_database.archive_item_category(category)
    unarchived = unarchive_item_category(
        fake_item_category_repo, fake_item_repo, USER_ID, category.id
    )
    expected = replace(category, archived_at=None)
    assert unarchived == ItemCategoryWithLinks(
        expected, (Reference(id=shopping.id, name="Shopping", archived_at=None),)
    )


def test_unarchive_item_category_unarchives_the_users_category(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    """DESIGN.md Archiving and Deleting: item categories can be archived and
    unarchived.
    """
    category = fake_database.add_item_category("Snacks", archived=True)
    unarchive_item_category(
        fake_item_category_repo, fake_item_repo, USER_ID, category.id
    )
    expected = replace(category, archived_at=None)
    assert fake_item_category_repo.get(USER_ID, category.id) == expected


def test_unarchive_item_category_restores_the_items_and_sizes_archived_with_it(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    """DESIGN.md Archiving and Deleting: unarchiving restores what was archived with
    it.
    """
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


def test_unarchive_item_category_leaves_an_active_category_unchanged(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    """DESIGN.md Lookup Resources: unarchiving an active record changes nothing."""
    category = fake_database.add_item_category("Snacks")
    item = fake_database.add_item(category, "Crisps", archived_at=EARLIER)
    size = fake_database.add_size(item, Decimal(150), SizeUnit.G, archived_at=EARLIER)
    unarchive_item_category(
        fake_item_category_repo, fake_item_repo, USER_ID, category.id
    )
    assert fake_item_category_repo.get(USER_ID, category.id) == category
    assert fake_database.items == {item.id: Owned(USER_ID, item)}
    assert fake_database.sizes == {size.id: OwnedByItem(item.id, size)}


def test_unarchive_item_category_returns_an_active_category_unchanged(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    """DESIGN.md Lookup Resources: unarchiving returns the record."""
    category = fake_database.add_item_category("Snacks")
    unarchived = unarchive_item_category(
        fake_item_category_repo, fake_item_repo, USER_ID, category.id
    )
    assert unarchived == ItemCategoryWithLinks(category, ())


def test_unarchive_item_category_raises_not_found_for_an_unknown_id(
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_item_repo: FakeItemRepository,
) -> None:
    """DESIGN.md Status Codes: 404 for not found."""
    with pytest.raises(NotFoundError):
        unarchive_item_category(
            fake_item_category_repo, fake_item_repo, USER_ID, UNKNOWN_ID
        )
