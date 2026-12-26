"""Tests for translating refused database writes into domain errors."""

from dataclasses import dataclass
from uuid import UUID

import pytest
from common_database_writes import (
    CHANGE_CATEGORY_TYPE,
    CHANGE_SIZE_VALUE,
    DELETE_ITEM,
    DELETE_ITEM_CATEGORY,
    DELETE_PAYEE,
    DELETE_TRANSACTION_CATEGORY,
    DUPLICATE_NAMES,
    DUPLICATE_PAYEE,
    RENAME_PAYEE,
)
from records import (
    PAYEES,
    World,
    add_line,
    add_payee,
    add_transaction,
    add_transaction_category,
    archive_transaction_category,
    link_categories,
    record_id,
    table_id_named,
)
from sql import bound_tstring, run
from sqlalchemy import Connection, TString
from sqlalchemy.exc import IntegrityError

from app.core.errors import (
    ArchivedError,
    Blocker,
    DomainError,
    InUseError,
    NameConflictError,
    TypeChangeError,
)
from app.repositories.sql_errors import translate_sql_constraint_errors

DELETES_IN_USE = [
    pytest.param(
        DELETE_TRANSACTION_CATEGORY,
        "transaction_category",
        Blocker.TRANSACTION,
        id="transaction category used by a transaction",
    ),
    pytest.param(
        DELETE_PAYEE,
        "payee",
        Blocker.TRANSACTION,
        id="payee used by a transaction",
    ),
    pytest.param(
        DELETE_ITEM,
        "item",
        Blocker.TRANSACTION,
        id="item used by a transaction",
    ),
    pytest.param(
        DELETE_ITEM_CATEGORY,
        "item_category",
        Blocker.ITEM,
        id="item category used by an item",
    ),
    pytest.param(
        DELETE_TRANSACTION_CATEGORY,
        "linked_category",
        Blocker.ITEM_CATEGORY,
        id="transaction category linked to an active item category",
    ),
]
ARCHIVED_CHANGES = [
    pytest.param(
        RENAME_PAYEE,
        "archived_payee",
        id="edit an archived record",
    ),
    pytest.param(
        "DELETE FROM transaction_category_item_categories"
        " WHERE transaction_category_id = :id",
        "archived_category",
        id="change a link of an archived category",
    ),
]


@dataclass
class Refusals(World):
    """Alice's world with the rows it lacks added, so particular writes are refused."""

    linked_category: UUID
    archived_category: UUID
    archived_payee: UUID


def translated_error(connection: Connection, sql: TString) -> DomainError:
    with (
        pytest.raises(DomainError) as caught,
        translate_sql_constraint_errors(connection),
    ):
        run(connection, sql)
    return caught.value


@pytest.fixture
def refusals(connection: Connection, alice: World) -> Refusals:
    linked_category = add_transaction_category(connection, alice.user, "Bills")
    archived_category = add_transaction_category(connection, alice.user, "Rent")
    for category in (linked_category, archived_category):
        link_categories(connection, category, alice.item_category)
    # Archived after linking, as a link can't be added to an archived category.
    archive_transaction_category(connection, archived_category)
    archived_payee = add_payee(connection, alice.user, "Market", archived=True)
    # Uses the category, the payee and, through its line, the item's size.
    transaction = add_transaction(
        connection, alice.user, alice.transaction_category, alice.payee
    )
    add_line(connection, transaction, alice.item_size, "3.50")
    return Refusals(
        **vars(alice),
        linked_category=linked_category,
        archived_category=archived_category,
        archived_payee=archived_payee,
    )


@pytest.mark.parametrize("raw_sql", DUPLICATE_NAMES)
def test_duplicate_name_is_a_name_conflict(
    connection: Connection, alice: World, raw_sql: str
) -> None:
    """DESIGN.md Architecture: a write the database refuses is translated into a domain
    error, such as a name conflict, from the constraint or trigger that refused it.
    """
    sql = bound_tstring(raw_sql, **vars(alice))
    error = translated_error(connection, sql)
    assert type(error) is NameConflictError


@pytest.mark.parametrize(("raw_sql", "record", "expected_blocker"), DELETES_IN_USE)
def test_refused_delete_is_in_use_by_what_blocks_it(
    connection: Connection,
    refusals: Refusals,
    raw_sql: str,
    record: str,
    expected_blocker: Blocker,
) -> None:
    """DESIGN.md Architecture: a write the database refuses is translated into a domain
    error, such as a name conflict, from the constraint or trigger that refused it.
    """
    sql = bound_tstring(raw_sql, id=record_id(record, refusals))
    error = translated_error(connection, sql)
    blocked_by = getattr(error, "blocked_by", None)
    assert (type(error), blocked_by) == (InUseError, expected_blocker)


def test_changed_transaction_category_type_is_a_type_change(
    connection: Connection, alice: World
) -> None:
    """DESIGN.md Architecture: a write the database refuses is translated into a domain
    error, such as a name conflict, from the constraint or trigger that refused it.
    """
    error = translated_error(
        connection,
        bound_tstring(CHANGE_CATEGORY_TYPE, id=alice.transaction_category),
    )
    assert type(error) is TypeChangeError


@pytest.mark.parametrize(("raw_sql", "record"), ARCHIVED_CHANGES)
def test_refused_change_while_archived_is_archived(
    connection: Connection, refusals: Refusals, raw_sql: str, record: str
) -> None:
    """DESIGN.md Architecture: a write the database refuses is translated into a domain
    error, such as a name conflict, from the constraint or trigger that refused it.
    """
    sql = bound_tstring(raw_sql, id=record_id(record, refusals))
    error = translated_error(connection, sql)
    assert type(error) is ArchivedError


def test_unmapped_constraint_is_raised_unchanged(
    connection: Connection, alice: World
) -> None:
    """DESIGN.md Architecture: a refused write that data access has no translation for
    is raised unchanged.
    """
    with (
        pytest.raises(IntegrityError),
        translate_sql_constraint_errors(connection),
    ):
        run(
            connection,
            bound_tstring(CHANGE_SIZE_VALUE, id=alice.item_size),
        )


def test_database_transaction_is_usable_after_a_translated_error(
    connection: Connection, alice: World
) -> None:
    """DESIGN.md Architecture: the database transaction stays usable after a translated
    refusal.
    """
    translated_error(
        connection,
        bound_tstring(DUPLICATE_PAYEE, user=alice.user),
    )
    found = table_id_named(PAYEES, connection, "Supermarket", alice.user)
    assert found == alice.payee
