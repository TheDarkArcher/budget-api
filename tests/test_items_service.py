"""Tests for the item business rules, with fake data access."""

from dataclasses import replace
from decimal import Decimal
from uuid import UUID

import pytest
from constants import ARCHIVED_AT
from fakes import (
    NOW,
    OTHER_USER_ID,
    UNKNOWN_ID,
    USER_ID,
    FakeDatabase,
    FakeItemCategoryRepository,
    FakeItemRepository,
    FakeTagRepository,
    ItemTagLink,
    Owned,
    stored_sizes,
)

from app.core.errors import (
    ArchivedError,
    InvalidReferenceError,
    NoSizeError,
    NotFoundError,
)
from app.domain.item_categories import ItemCategory
from app.domain.items import (
    Item,
    ItemCriteria,
    ItemSize,
    ItemSort,
    ItemWithCategory,
    ItemWithDetails,
    Size,
    SizeUnit,
)
from app.domain.lists import ArchivedFilter, RecordPage, SortOrder
from app.domain.references import Reference
from app.services.items import (
    ItemNameConflictError,
    ItemParentArchivedError,
    archive_item,
    create_item,
    delete_item,
    get_item,
    list_item_sizes,
    list_items,
    unarchive_item,
    update_item,
)

# ============================
# |   Helpers and fixtures   |
# ============================


SIZES = [Size(Decimal(2), SizeUnit.L), Size(Decimal(500), SizeUnit.ML)]
CRITERIA = ItemCriteria(
    q="milk",
    archived=ArchivedFilter.ALL,
    sort=ItemSort.ITEM_CATEGORY,
    order=SortOrder.DESC,
    page=2,
    page_size=10,
    item_category_id=UUID("0192f0c4-0000-7000-8000-0000000000aa"),
    tag_ids=frozenset({UUID("0192f0c4-0000-7000-8000-0000000000cc")}),
    transaction_category_id=UUID("0192f0c4-0000-7000-8000-0000000000bb"),
)


def expected_item_category_reference(item_category: ItemCategory) -> Reference:
    return Reference(
        id=item_category.id,
        name=item_category.name,
        archived_at=item_category.archived_at,
    )


def invalid_item_category_id(fake_database: FakeDatabase, reference: str) -> UUID:
    match reference:
        case "another user's":
            return fake_database.add_item_category("Drinks", OTHER_USER_ID).id
        case "archived":
            return fake_database.add_item_category("Old", archived=True).id
        case _:
            return UNKNOWN_ID


def invalid_tag_id(fake_database: FakeDatabase, reference: str) -> UUID:
    match reference:
        case "another user's":
            return fake_database.add_tag("Dairy", OTHER_USER_ID).id
        case _:
            return UNKNOWN_ID


def references_with_an_unknown_one(
    drinks: ItemCategory, reference: str
) -> tuple[UUID, list[UUID]]:
    match reference:
        case "tag":
            return drinks.id, [UNKNOWN_ID]
        case _:
            return UNKNOWN_ID, []


@pytest.fixture
def drinks(fake_database: FakeDatabase) -> ItemCategory:
    return fake_database.add_item_category("Drinks")


@pytest.fixture
def milk(fake_database: FakeDatabase, drinks: ItemCategory) -> Item:
    item = fake_database.add_item(drinks, "Milk")
    fake_database.add_size(item, Decimal(2), SizeUnit.L)
    return item


@pytest.fixture
def archived_milk(fake_database: FakeDatabase, drinks: ItemCategory) -> Item:
    item = fake_database.add_item(drinks, "Milk", archived_at=ARCHIVED_AT)
    fake_database.add_size(item, Decimal(2), SizeUnit.L, archived_at=ARCHIVED_AT)
    return item


# ==============
# |   Create   |
# ==============


def test_create_item_stores_an_active_item_with_its_sizes(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_tag_repo: FakeTagRepository,
    drinks: ItemCategory,
) -> None:
    created = create_item(
        fake_item_repo,
        fake_item_category_repo,
        fake_tag_repo,
        USER_ID,
        "Milk",
        drinks.id,
        SIZES,
        [],
    )
    expected_item = Item(
        id=created.item.id, name="Milk", item_category_id=drinks.id, archived_at=None
    )
    assert fake_database.items == {created.item.id: Owned(USER_ID, expected_item)}
    assert stored_sizes(fake_database) == {
        (created.item.id, Size(Decimal(2), SizeUnit.L), None),
        (created.item.id, Size(Decimal(500), SizeUnit.ML), None),
    }


def test_create_item_stores_its_tags(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_tag_repo: FakeTagRepository,
    drinks: ItemCategory,
) -> None:
    dairy = fake_database.add_tag("Dairy")
    created = create_item(
        fake_item_repo,
        fake_item_category_repo,
        fake_tag_repo,
        USER_ID,
        "Milk",
        drinks.id,
        SIZES,
        [dairy.id],
    )
    assert fake_database.item_tag_links == {ItemTagLink(created.item.id, dairy.id)}


def test_create_item_raises_no_size_without_one(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_tag_repo: FakeTagRepository,
    drinks: ItemCategory,
) -> None:
    with pytest.raises(NoSizeError):
        create_item(
            fake_item_repo,
            fake_item_category_repo,
            fake_tag_repo,
            USER_ID,
            "Milk",
            drinks.id,
            [],
            [],
        )
    assert fake_database.items == {}


@pytest.mark.parametrize("reference", ["unknown", "another user's", "archived"])
def test_create_item_raises_invalid_reference_for_its_item_category(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_tag_repo: FakeTagRepository,
    reference: str,
) -> None:
    category_id = invalid_item_category_id(fake_database, reference)
    with pytest.raises(InvalidReferenceError) as raised:
        create_item(
            fake_item_repo,
            fake_item_category_repo,
            fake_tag_repo,
            USER_ID,
            "Milk",
            category_id,
            SIZES,
            [],
        )
    assert raised.value.ids == {category_id}
    assert fake_database.items == {}


@pytest.mark.parametrize("reference", ["unknown", "another user's"])
def test_create_item_raises_invalid_reference_for_a_tag(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_tag_repo: FakeTagRepository,
    drinks: ItemCategory,
    reference: str,
) -> None:
    dairy = fake_database.add_tag("Dairy")
    tag_id = invalid_tag_id(fake_database, reference)
    with pytest.raises(InvalidReferenceError) as raised:
        create_item(
            fake_item_repo,
            fake_item_category_repo,
            fake_tag_repo,
            USER_ID,
            "Milk",
            drinks.id,
            SIZES,
            [dairy.id, tag_id],
        )
    assert raised.value.ids == {tag_id}
    assert fake_database.items == {}


@pytest.mark.parametrize("reference", ["item category", "tag"])
def test_create_item_raises_invalid_reference_even_if_the_name_is_in_use(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_tag_repo: FakeTagRepository,
    drinks: ItemCategory,
    reference: str,
) -> None:
    fake_database.add_item(drinks, "Milk")
    category_id, tag_ids = references_with_an_unknown_one(drinks, reference)
    with pytest.raises(InvalidReferenceError):
        create_item(
            fake_item_repo,
            fake_item_category_repo,
            fake_tag_repo,
            USER_ID,
            "Milk",
            category_id,
            SIZES,
            tag_ids,
        )


def test_create_item_raises_name_conflict_naming_the_item_and_its_category(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_tag_repo: FakeTagRepository,
    drinks: ItemCategory,
) -> None:
    dairy = fake_database.add_item_category("Dairy")
    existing = fake_database.add_item(dairy, "Milk")
    with pytest.raises(ItemNameConflictError) as raised:
        create_item(
            fake_item_repo,
            fake_item_category_repo,
            fake_tag_repo,
            USER_ID,
            "MILK",
            drinks.id,
            SIZES,
            [],
        )
    assert (raised.value.existing, raised.value.item_category) == (
        existing,
        expected_item_category_reference(dairy),
    )


# ===========
# |   Get   |
# ===========


def test_get_item_returns_the_users_item_with_its_category_sizes_and_tags(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
    drinks: ItemCategory,
) -> None:
    item = fake_database.add_item(drinks, "Milk")
    size = fake_database.add_size(item, Decimal(2), SizeUnit.L)
    dairy = fake_database.add_tag("Dairy")
    fake_database.tag_item(item, dairy)
    assert get_item(
        fake_item_repo, fake_item_category_repo, USER_ID, item.id
    ) == ItemWithDetails(
        item,
        expected_item_category_reference(drinks),
        (ItemSize(id=size.id, value=Decimal(2), unit=SizeUnit.L, archived_at=None),),
        (dairy,),
    )


def test_get_item_raises_not_found_for_another_users_item(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
) -> None:
    category = fake_database.add_item_category("Drinks", OTHER_USER_ID)
    item = fake_database.add_item(category, "Milk", OTHER_USER_ID)
    with pytest.raises(NotFoundError):
        get_item(fake_item_repo, fake_item_category_repo, USER_ID, item.id)


def test_get_item_raises_not_found_for_an_unknown_id(
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
) -> None:
    with pytest.raises(NotFoundError):
        get_item(fake_item_repo, fake_item_category_repo, USER_ID, UNKNOWN_ID)


# ============
# |   List   |
# ============


def test_list_items_returns_the_repositorys_page_for_the_criteria(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    drinks: ItemCategory,
) -> None:
    item = fake_database.add_item(drinks, "Milk")
    other_category = fake_database.add_item_category("Drinks", OTHER_USER_ID)
    fake_database.add_item(other_category, "Juice", OTHER_USER_ID)
    assert list_items(fake_item_repo, USER_ID, CRITERIA) == RecordPage(
        [ItemWithCategory(item, expected_item_category_reference(drinks))], 1
    )
    assert fake_item_repo.list_criteria == CRITERIA


# ==============
# |   Update   |
# ==============


def test_update_item_returns_the_item_with_its_new_values(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_tag_repo: FakeTagRepository,
    milk: Item,
) -> None:
    dairy = fake_database.add_item_category("Dairy")
    basics = fake_database.add_tag("Basics")
    treats = fake_database.add_tag("Treats")
    fake_database.tag_item(milk, basics)
    updated = update_item(
        fake_item_repo,
        fake_item_category_repo,
        fake_tag_repo,
        USER_ID,
        milk.id,
        "Yoghurt",
        dairy.id,
        [Size(Decimal(500), SizeUnit.G)],
        [treats.id],
    )
    expected = Item(
        id=milk.id, name="Yoghurt", item_category_id=dairy.id, archived_at=None
    )
    (size,) = updated.sizes
    assert updated == ItemWithDetails(
        expected,
        expected_item_category_reference(dairy),
        (ItemSize(id=size.id, value=Decimal(500), unit=SizeUnit.G, archived_at=None),),
        (treats,),
    )
    assert fake_item_repo.get(USER_ID, milk.id) == expected


def test_update_item_raises_archived_even_if_a_reference_is_invalid(
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_tag_repo: FakeTagRepository,
    archived_milk: Item,
) -> None:
    with pytest.raises(ArchivedError):
        update_item(
            fake_item_repo,
            fake_item_category_repo,
            fake_tag_repo,
            USER_ID,
            archived_milk.id,
            "Milk",
            UNKNOWN_ID,
            SIZES,
            [],
        )


def test_update_item_raises_archived_even_if_the_name_is_in_use(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_tag_repo: FakeTagRepository,
    drinks: ItemCategory,
    archived_milk: Item,
) -> None:
    juice = fake_database.add_item(drinks, "Juice")
    fake_database.add_size(juice, Decimal(2), SizeUnit.L)
    with pytest.raises(ArchivedError):
        update_item(
            fake_item_repo,
            fake_item_category_repo,
            fake_tag_repo,
            USER_ID,
            archived_milk.id,
            "Juice",
            drinks.id,
            SIZES,
            [],
        )


def test_update_item_raises_no_size_without_one(
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_tag_repo: FakeTagRepository,
    drinks: ItemCategory,
    milk: Item,
) -> None:
    with pytest.raises(NoSizeError):
        update_item(
            fake_item_repo,
            fake_item_category_repo,
            fake_tag_repo,
            USER_ID,
            milk.id,
            "Yoghurt",
            drinks.id,
            [],
            [],
        )
    assert fake_item_repo.get(USER_ID, milk.id) == milk


@pytest.mark.parametrize("reference", ["unknown", "another user's", "archived"])
def test_update_item_raises_invalid_reference_for_its_item_category(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_tag_repo: FakeTagRepository,
    milk: Item,
    reference: str,
) -> None:
    category_id = invalid_item_category_id(fake_database, reference)
    with pytest.raises(InvalidReferenceError) as raised:
        update_item(
            fake_item_repo,
            fake_item_category_repo,
            fake_tag_repo,
            USER_ID,
            milk.id,
            "Yoghurt",
            category_id,
            SIZES,
            [],
        )
    assert raised.value.ids == {category_id}
    assert fake_item_repo.get(USER_ID, milk.id) == milk


@pytest.mark.parametrize("reference", ["unknown", "another user's"])
def test_update_item_raises_invalid_reference_for_a_tag(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_tag_repo: FakeTagRepository,
    drinks: ItemCategory,
    milk: Item,
    reference: str,
) -> None:
    dairy = fake_database.add_tag("Dairy")
    tag_id = invalid_tag_id(fake_database, reference)
    with pytest.raises(InvalidReferenceError) as raised:
        update_item(
            fake_item_repo,
            fake_item_category_repo,
            fake_tag_repo,
            USER_ID,
            milk.id,
            "Yoghurt",
            drinks.id,
            SIZES,
            [dairy.id, tag_id],
        )
    assert raised.value.ids == {tag_id}
    assert fake_item_repo.get(USER_ID, milk.id) == milk


@pytest.mark.parametrize("reference", ["item category", "tag"])
def test_update_item_raises_invalid_reference_even_if_the_name_is_in_use(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_tag_repo: FakeTagRepository,
    drinks: ItemCategory,
    milk: Item,
    reference: str,
) -> None:
    juice = fake_database.add_item(drinks, "Juice")
    fake_database.add_size(juice, Decimal(2), SizeUnit.L)
    category_id, tag_ids = references_with_an_unknown_one(drinks, reference)
    with pytest.raises(InvalidReferenceError):
        update_item(
            fake_item_repo,
            fake_item_category_repo,
            fake_tag_repo,
            USER_ID,
            milk.id,
            "Juice",
            category_id,
            SIZES,
            tag_ids,
        )


def test_update_item_raises_name_conflict_naming_the_item_and_its_category(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_tag_repo: FakeTagRepository,
    drinks: ItemCategory,
    milk: Item,
) -> None:
    breakfast = fake_database.add_item_category("Breakfast")
    existing = fake_database.add_item(breakfast, "Juice")
    fake_database.add_size(existing, Decimal(2), SizeUnit.L)
    with pytest.raises(ItemNameConflictError) as raised:
        update_item(
            fake_item_repo,
            fake_item_category_repo,
            fake_tag_repo,
            USER_ID,
            milk.id,
            "juice",
            drinks.id,
            SIZES,
            [],
        )
    assert (raised.value.existing, raised.value.item_category) == (
        existing,
        expected_item_category_reference(breakfast),
    )


def test_update_item_raises_not_found_for_another_users_item(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_tag_repo: FakeTagRepository,
    drinks: ItemCategory,
) -> None:
    category = fake_database.add_item_category("Drinks", OTHER_USER_ID)
    item = fake_database.add_item(category, "Milk", OTHER_USER_ID)
    fake_database.add_size(item, Decimal(2), SizeUnit.L)
    with pytest.raises(NotFoundError):
        update_item(
            fake_item_repo,
            fake_item_category_repo,
            fake_tag_repo,
            USER_ID,
            item.id,
            "Milk",
            drinks.id,
            SIZES,
            [],
        )


def test_update_item_raises_not_found_for_an_unknown_id(
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_tag_repo: FakeTagRepository,
    drinks: ItemCategory,
) -> None:
    with pytest.raises(NotFoundError):
        update_item(
            fake_item_repo,
            fake_item_category_repo,
            fake_tag_repo,
            USER_ID,
            UNKNOWN_ID,
            "Milk",
            drinks.id,
            SIZES,
            [],
        )


# =============================
# |   Archive and unarchive   |
# =============================


def test_archive_item_archives_its_sizes_at_its_archive_time(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
    milk: Item,
) -> None:
    (size,) = fake_item_repo.current_sizes(USER_ID, milk.id)
    archive_item(fake_item_repo, fake_item_category_repo, USER_ID, milk.id)
    assert fake_database.items == {
        milk.id: Owned(USER_ID, replace(milk, archived_at=NOW))
    }
    assert stored_sizes(fake_database) == {(milk.id, Size(size.value, size.unit), NOW)}


def test_archive_item_returns_it_with_the_sizes_archived_with_it(
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
    drinks: ItemCategory,
    milk: Item,
) -> None:
    (size,) = fake_item_repo.current_sizes(USER_ID, milk.id)
    archived = archive_item(fake_item_repo, fake_item_category_repo, USER_ID, milk.id)
    assert archived == ItemWithDetails(
        replace(milk, archived_at=NOW),
        expected_item_category_reference(drinks),
        (replace(size, archived_at=NOW),),
        (),
    )


def test_archive_item_leaves_an_archived_item_unchanged(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
    archived_milk: Item,
) -> None:
    sizes = dict(fake_database.sizes)
    archived = archive_item(
        fake_item_repo, fake_item_category_repo, USER_ID, archived_milk.id
    )
    assert archived.item == archived_milk
    assert fake_database.items == {archived_milk.id: Owned(USER_ID, archived_milk)}
    assert fake_database.sizes == sizes


def test_archive_item_raises_not_found_for_another_users_item(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
) -> None:
    category = fake_database.add_item_category("Drinks", OTHER_USER_ID)
    item = fake_database.add_item(category, "Milk", OTHER_USER_ID)
    fake_database.add_size(item, Decimal(2), SizeUnit.L)
    with pytest.raises(NotFoundError):
        archive_item(fake_item_repo, fake_item_category_repo, USER_ID, item.id)


def test_unarchive_item_restores_the_sizes_archived_with_it(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
    archived_milk: Item,
) -> None:
    unarchive_item(fake_item_repo, fake_item_category_repo, USER_ID, archived_milk.id)
    assert fake_database.items == {
        archived_milk.id: Owned(USER_ID, replace(archived_milk, archived_at=None))
    }
    assert stored_sizes(fake_database) == {
        (archived_milk.id, Size(Decimal(2), SizeUnit.L), None)
    }


def test_unarchive_item_leaves_an_active_item_unchanged(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
    milk: Item,
) -> None:
    sizes = dict(fake_database.sizes)
    unarchived = unarchive_item(
        fake_item_repo, fake_item_category_repo, USER_ID, milk.id
    )
    assert unarchived.item == milk
    assert fake_database.items == {milk.id: Owned(USER_ID, milk)}
    assert fake_database.sizes == sizes


def test_unarchive_item_raises_parent_archived_naming_its_item_category(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
    drinks: ItemCategory,
    archived_milk: Item,
) -> None:
    archived_drinks = fake_database.archive_item_category(drinks)
    with pytest.raises(ItemParentArchivedError) as raised:
        unarchive_item(
            fake_item_repo, fake_item_category_repo, USER_ID, archived_milk.id
        )
    assert raised.value.item_category == expected_item_category_reference(
        archived_drinks
    )
    assert fake_database.items == {archived_milk.id: Owned(USER_ID, archived_milk)}


def test_unarchive_item_raises_not_found_for_another_users_item(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    fake_item_category_repo: FakeItemCategoryRepository,
) -> None:
    category = fake_database.add_item_category("Drinks", OTHER_USER_ID)
    item = fake_database.add_item(
        category, "Milk", OTHER_USER_ID, archived_at=ARCHIVED_AT
    )
    fake_database.add_size(item, Decimal(2), SizeUnit.L, archived_at=ARCHIVED_AT)
    with pytest.raises(NotFoundError):
        unarchive_item(fake_item_repo, fake_item_category_repo, USER_ID, item.id)


# ==============
# |   Delete   |
# ==============


def test_delete_item_removes_the_users_item(
    fake_database: FakeDatabase, fake_item_repo: FakeItemRepository, milk: Item
) -> None:
    delete_item(fake_item_repo, USER_ID, milk.id)
    assert fake_database.items == {}


def test_delete_item_raises_not_found_for_another_users_item(
    fake_database: FakeDatabase, fake_item_repo: FakeItemRepository
) -> None:
    category = fake_database.add_item_category("Drinks", OTHER_USER_ID)
    item = fake_database.add_item(category, "Milk", OTHER_USER_ID)
    fake_database.add_size(item, Decimal(2), SizeUnit.L)
    with pytest.raises(NotFoundError):
        delete_item(fake_item_repo, USER_ID, item.id)
    assert fake_database.items == {item.id: Owned(OTHER_USER_ID, item)}


# ==================
# |   List sizes   |
# ==================


def test_list_item_sizes_returns_the_repositorys_sizes_for_the_filter(
    fake_database: FakeDatabase,
    fake_item_repo: FakeItemRepository,
    drinks: ItemCategory,
) -> None:
    item = fake_database.add_item(drinks, "Milk")
    two_litres = fake_database.add_size(item, Decimal(2), SizeUnit.L)
    one_litre = fake_database.add_size(
        item, Decimal(1), SizeUnit.L, archived_at=ARCHIVED_AT
    )
    sizes = list_item_sizes(fake_item_repo, USER_ID, item.id, ArchivedFilter.ALL)
    assert sizes == (one_litre, two_litres)
    assert fake_item_repo.sizes_filter == ArchivedFilter.ALL


def test_list_item_sizes_raises_not_found_for_another_users_item(
    fake_database: FakeDatabase, fake_item_repo: FakeItemRepository
) -> None:
    category = fake_database.add_item_category("Drinks", OTHER_USER_ID)
    item = fake_database.add_item(category, "Milk", OTHER_USER_ID)
    fake_database.add_size(item, Decimal(2), SizeUnit.L)
    with pytest.raises(NotFoundError):
        list_item_sizes(fake_item_repo, USER_ID, item.id, ArchivedFilter.FALSE)
