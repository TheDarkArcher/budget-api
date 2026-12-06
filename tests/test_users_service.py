"""Tests for the user business rules, with fake data access."""

import pytest
from fakes import (
    USER_ID,
    FakeDatabase,
    FakeItemCategoryRepository,
    FakeTransactionCategoryRepository,
    FakeUserRepository,
)

from app.domain.users import User
from app.services import users
from app.services.users import get_user, provision_user

# ============================
# |   Helpers and fixtures   |
# ============================


# ====================
# |   Provisioning   |
# ====================


def test_creates_the_default_transaction_categories(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    provision_user(fake_item_category_repo, fake_transaction_category_repo, USER_ID)
    created = [
        (owner, category.name, category.type)
        for owner, category in fake_database.transaction_categories.values()
    ]
    assert sorted(created) == sorted(
        [
            (USER_ID, "Salary", "income"),
            (USER_ID, "Groceries", "expense"),
            (USER_ID, "Rent", "expense"),
            (USER_ID, "Bills", "expense"),
        ]
    )


def test_creates_the_default_item_categories(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    provision_user(fake_item_category_repo, fake_transaction_category_repo, USER_ID)
    created = [
        (owner, category.name)
        for owner, category in fake_database.item_categories.values()
    ]
    assert sorted(created) == sorted(
        [
            (USER_ID, "Food & Drink"),
            (USER_ID, "Household"),
            (USER_ID, "Personal Care"),
            (USER_ID, "General / Other"),
        ]
    )


def test_links_the_default_categories(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    provision_user(fake_item_category_repo, fake_transaction_category_repo, USER_ID)
    transaction_categories = fake_database.transaction_categories
    item_categories = fake_database.item_categories
    links = [
        (
            transaction_categories[link.transaction_category_id].record.name,
            item_categories[link.item_category_id].record.name,
        )
        for link in fake_database.category_links
    ]
    assert sorted(links) == sorted(
        [
            ("Salary", "General / Other"),
            ("Groceries", "Food & Drink"),
            ("Groceries", "Household"),
            ("Groceries", "Personal Care"),
            ("Rent", "General / Other"),
            ("Bills", "Household"),
            ("Bills", "General / Other"),
        ]
    )


def test_a_misspelt_item_category_link_fails_instead_of_adding_a_category(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(users.DEFAULT_CATEGORY_LINKS, "Groceries", ("Food and Drink",))
    with pytest.raises(KeyError, match="Food and Drink"):
        provision_user(fake_item_category_repo, fake_transaction_category_repo, USER_ID)
    assert "Food and Drink" not in {
        category.name for _, category in fake_database.item_categories.values()
    }


def test_a_misspelt_transaction_category_link_fails_instead_of_adding_a_category(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    links = dict(users.DEFAULT_CATEGORY_LINKS)
    links["Grocerise"] = links.pop("Groceries")
    monkeypatch.setattr(users, "DEFAULT_CATEGORY_LINKS", links)
    with pytest.raises(KeyError, match="Groceries"):
        provision_user(fake_item_category_repo, fake_transaction_category_repo, USER_ID)
    categories = fake_database.transaction_categories.values()
    assert "Grocerise" not in {category.name for _, category in categories}


def test_default_links_only_use_default_categories() -> None:
    # A stray or misspelt entry would otherwise be silently ignored.
    links = users.DEFAULT_CATEGORY_LINKS
    assert links.keys() == users.DEFAULT_TRANSACTION_CATEGORIES.keys()
    linked = {name for names in links.values() for name in names}
    assert linked <= set(users.DEFAULT_ITEM_CATEGORIES)


# ======================
# |   Getting a user   |
# ======================


def test_get_user_returns_the_user(fake_user_repo: FakeUserRepository) -> None:
    fake_user_repo.create(USER_ID, "Someone")
    assert get_user(fake_user_repo, USER_ID) == User(id=USER_ID, name="Someone")


def test_get_user_returns_none_for_an_unknown_id(
    fake_user_repo: FakeUserRepository,
) -> None:
    assert get_user(fake_user_repo, USER_ID) is None
