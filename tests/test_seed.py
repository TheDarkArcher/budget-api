"""Tests for the seed script, against the real database."""

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import pytest
from sql import rows
from sqlalchemy import Connection, tstring
from sqlalchemy.exc import SQLAlchemyError

import seed
from app.core.dummy_user import DUMMY_USER_ID
from app.repositories.item_categories import SQLItemCategoryRepository
from app.repositories.transaction_categories import SQLTransactionCategoryRepository
from app.repositories.users import SQLUserRepository

# ============================
# |   Helpers and fixtures   |
# ============================


EXPECTED_TRANSACTION_CATEGORIES = {
    ("Salary", "income"),
    ("Groceries", "expense"),
    ("Rent", "expense"),
    ("Bills", "expense"),
}
EXPECTED_ITEM_CATEGORIES = {
    ("Food & Drink",),
    ("Household",),
    ("Personal Care",),
    ("General / Other",),
}
EXPECTED_LINKS = {
    ("Salary", "General / Other"),
    ("Groceries", "Food & Drink"),
    ("Groceries", "Household"),
    ("Groceries", "Personal Care"),
    ("Rent", "General / Other"),
    ("Bills", "Household"),
    ("Bills", "General / Other"),
}


@dataclass
class SavepointEngine:
    """Stands in for the engine, so nothing the script commits outlives a test.

    Each transaction it begins is a savepoint in the test's connection.
    """

    connection: Connection

    @contextmanager
    def begin(self) -> Generator[Connection]:
        with self.connection.begin_nested():
            yield self.connection


def seed_on(connection: Connection) -> bool:
    return seed.seed_dummy_user(
        SQLUserRepository(connection),
        SQLItemCategoryRepository(connection),
        SQLTransactionCategoryRepository(connection),
    )


def dummy_user_data(connection: Connection) -> dict[str, set[tuple[Any, ...]]]:
    user = DUMMY_USER_ID
    return {
        "user": rows(connection, tstring(t"SELECT name FROM users WHERE id = {user}")),
        "transaction categories": rows(
            connection,
            tstring(t"""
                SELECT name, type::text
                FROM transaction_categories
                WHERE user_id = {user}
            """),
        ),
        "item categories": rows(
            connection,
            tstring(t"SELECT name FROM item_categories WHERE user_id = {user}"),
        ),
        "links": rows(
            connection,
            tstring(t"""
                SELECT transaction_categories.name, item_categories.name
                FROM transaction_category_item_categories
                    JOIN transaction_categories ON transaction_categories.id
                        = transaction_category_item_categories.transaction_category_id
                    JOIN item_categories ON item_categories.id
                        = transaction_category_item_categories.item_category_id
                WHERE transaction_categories.user_id = {user}
            """),
        ),
    }


def make_provisioning_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(
        item_category_repo: object, transaction_category_repo: object, user_id: object
    ) -> None:
        raise SQLAlchemyError("provisioning failed")

    # Fails after the user has been inserted, in the same transaction.
    monkeypatch.setattr(seed, "provision_user", fail)


@pytest.fixture
def savepoint_engine(connection: Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(seed, "get_engine", lambda: SavepointEngine(connection))


# ===============
# |   Seeding   |
# ===============


def test_seeds_the_dummy_user_with_the_default_data(connection: Connection) -> None:
    """DESIGN.md Local Development: the Milestone 1 seed script calls provision_user()
    for the dummy user, creating its default categories and links.
    """
    seed_on(connection)
    assert dummy_user_data(connection) == {
        "user": {("Dummy user",)},
        "transaction categories": EXPECTED_TRANSACTION_CATEGORIES,
        "item categories": EXPECTED_ITEM_CATEGORIES,
        "links": EXPECTED_LINKS,
    }


def test_seeding_again_changes_nothing(connection: Connection) -> None:
    """DESIGN.md Local Development: seeding again once the dummy user exists changes
    nothing.
    """
    seed_on(connection)
    before = dummy_user_data(connection)
    seed_on(connection)
    assert dummy_user_data(connection) == before


# ====================
# |   Command line   |
# ====================


@pytest.mark.usefixtures("savepoint_engine")
def test_main_creates_the_dummy_user(connection: Connection) -> None:
    """DESIGN.md Local Development: the Milestone 1 seed script creates the dummy
    user.
    """
    seed.main()
    assert dummy_user_data(connection)["user"] == {("Dummy user",)}


@pytest.mark.usefixtures("savepoint_engine")
def test_main_exits_with_success_after_creating_the_dummy_user() -> None:
    """DESIGN.md Local Development: the seed script exits with 0 when it creates the
    dummy user.
    """
    assert seed.main() == 0


@pytest.mark.usefixtures("savepoint_engine")
def test_main_exits_with_success_after_finding_an_existing_dummy_user() -> None:
    """DESIGN.md Local Development: the seed script exits with 0 when it finds that the
    dummy user already exists.
    """
    seed.main()
    assert seed.main() == 0


@pytest.mark.usefixtures("savepoint_engine")
def test_a_failed_seed_leaves_nothing_behind(
    connection: Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DESIGN.md Architecture: all the implementations used for one unit of work share a
    single connection, so the work runs in one database transaction.
    """
    make_provisioning_fail(monkeypatch)
    seed.main()
    assert dummy_user_data(connection)["user"] == set()


@pytest.mark.usefixtures("savepoint_engine")
def test_a_failed_seed_exits_with_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """DESIGN.md Local Development: the seed script exits with 1 when seeding fails."""
    make_provisioning_fail(monkeypatch)
    assert seed.main() == 1
