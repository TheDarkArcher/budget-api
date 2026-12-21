"""Tests for the user business rules, with fake data access."""

import pytest
from fakes import (
    USER_ID,
    FakeDatabase,
    FakeItemCategoryRepository,
    FakeTransactionCategoryRepository,
)

from app.services import users
from app.services.users import provision_user


def test_creates_the_default_transaction_categories(
    fake_database: FakeDatabase,
    fake_item_category_repo: FakeItemCategoryRepository,
    fake_transaction_category_repo: FakeTransactionCategoryRepository,
) -> None:
    """DESIGN.md Categories: a new user is given the default transaction categories."""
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
    """DESIGN.md Categories: a new user is given the default item categories."""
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
    """DESIGN.md Categories: a new user is given the default links between their
    categories.
    """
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
    """DESIGN.md Categories: a new user's default categories are linked as the Linked
    item categories table lists.
    """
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
    """DESIGN.md Categories: a new user's default categories are linked as the Linked
    item categories table lists.
    """
    links = dict(users.DEFAULT_CATEGORY_LINKS)
    links["Grocerise"] = links.pop("Groceries")
    monkeypatch.setattr(users, "DEFAULT_CATEGORY_LINKS", links)
    with pytest.raises(KeyError, match="Groceries"):
        provision_user(fake_item_category_repo, fake_transaction_category_repo, USER_ID)
    categories = fake_database.transaction_categories.values()
    assert "Grocerise" not in {category.name for _, category in categories}


def test_default_links_only_use_default_categories() -> None:
    """DESIGN.md Categories: a new user's default categories are linked as the Linked
    item categories table lists.
    """
    # A stray or misspelt entry would otherwise be silently ignored.
    links = users.DEFAULT_CATEGORY_LINKS
    assert links.keys() == users.DEFAULT_TRANSACTION_CATEGORIES.keys()
    linked = {name for names in links.values() for name in names}
    assert linked <= set(users.DEFAULT_ITEM_CATEGORIES)
