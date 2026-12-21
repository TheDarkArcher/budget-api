"""Tests for the payee business rules, with fake data access."""

from dataclasses import replace

import pytest
from fakes import (
    UNKNOWN_ID,
    USER_ID,
    FakeDatabase,
    FakePayeeRepository,
    Owned,
)

from app.core.errors import ArchivedError, NotFoundError
from app.services.payees import (
    PayeeNameConflictError,
    archive_payee,
    create_payee,
    delete_payee,
    get_payee,
    unarchive_payee,
    update_payee,
)

# ==============
# |   Create   |
# ==============


def test_create_payee_raises_name_conflict_naming_the_payee_with_the_name(
    fake_payee_repo: FakePayeeRepository,
) -> None:
    """DESIGN.md Errors: /problems/name-conflict carries existing, the clashing
    record.
    """
    existing = fake_payee_repo.create(USER_ID, "Corner Store")
    with pytest.raises(PayeeNameConflictError) as raised:
        create_payee(fake_payee_repo, USER_ID, "corner store")
    assert raised.value.existing == existing


# ===========
# |   Get   |
# ===========


def test_get_payee_raises_not_found_for_an_unknown_id(
    fake_payee_repo: FakePayeeRepository,
) -> None:
    """DESIGN.md Status Codes: 404 for not found."""
    with pytest.raises(NotFoundError):
        get_payee(fake_payee_repo, USER_ID, UNKNOWN_ID)


# ==============
# |   Update   |
# ==============


def test_update_payee_raises_not_found_for_an_unknown_id(
    fake_payee_repo: FakePayeeRepository,
) -> None:
    """DESIGN.md Status Codes: 404 for not found."""
    with pytest.raises(NotFoundError):
        update_payee(fake_payee_repo, USER_ID, UNKNOWN_ID, "Corner Shop")


def test_update_payee_raises_archived_for_an_archived_payee_even_if_the_name_is_used(
    fake_database: FakeDatabase,
    fake_payee_repo: FakePayeeRepository,
) -> None:
    """DESIGN.md Errors: editing an archived record comes before name conflicts in the
    error order.
    """
    fake_payee_repo.create(USER_ID, "Supermarket")
    payee = fake_database.archive_payee(fake_payee_repo.create(USER_ID, "Corner Store"))
    with pytest.raises(ArchivedError):
        update_payee(fake_payee_repo, USER_ID, payee.id, "Supermarket")


def test_update_payee_raises_name_conflict_naming_the_payee_with_the_name(
    fake_payee_repo: FakePayeeRepository,
) -> None:
    """DESIGN.md Errors: /problems/name-conflict carries existing, the clashing
    record.
    """
    existing = fake_payee_repo.create(USER_ID, "Supermarket")
    payee = fake_payee_repo.create(USER_ID, "Corner Store")
    with pytest.raises(PayeeNameConflictError) as raised:
        update_payee(fake_payee_repo, USER_ID, payee.id, "supermarket")
    assert raised.value.existing == existing


# ==============
# |   Delete   |
# ==============


def test_delete_payee_raises_not_found_for_an_unknown_id(
    fake_payee_repo: FakePayeeRepository,
) -> None:
    """DESIGN.md Status Codes: 404 for not found."""
    with pytest.raises(NotFoundError):
        delete_payee(fake_payee_repo, USER_ID, UNKNOWN_ID)


# =============================
# |   Archive and unarchive   |
# =============================


def test_archive_payee_archives_the_users_payee(
    fake_database: FakeDatabase,
    fake_payee_repo: FakePayeeRepository,
) -> None:
    """DESIGN.md Archiving and Deleting: payees can be archived and unarchived."""
    payee = fake_payee_repo.create(USER_ID, "Corner Store")
    archive_payee(fake_payee_repo, USER_ID, payee.id)
    expected = replace(payee, archived_at=fake_database.now)
    assert fake_database.payees == {payee.id: Owned(USER_ID, expected)}


def test_archive_payee_leaves_an_archived_payee_unchanged(
    fake_database: FakeDatabase,
    fake_payee_repo: FakePayeeRepository,
) -> None:
    """DESIGN.md Lookup Resources: archiving an archived record changes nothing."""
    payee = fake_database.archive_payee(fake_payee_repo.create(USER_ID, "Corner Store"))
    archive_payee(fake_payee_repo, USER_ID, payee.id)
    assert fake_database.payees == {payee.id: Owned(USER_ID, payee)}


def test_archive_payee_returns_an_archived_payee_unchanged(
    fake_database: FakeDatabase,
    fake_payee_repo: FakePayeeRepository,
) -> None:
    """DESIGN.md Lookup Resources: archiving returns the record."""
    payee = fake_database.archive_payee(fake_payee_repo.create(USER_ID, "Corner Store"))
    assert archive_payee(fake_payee_repo, USER_ID, payee.id) == payee


def test_archive_payee_raises_not_found_for_an_unknown_id(
    fake_payee_repo: FakePayeeRepository,
) -> None:
    """DESIGN.md Status Codes: 404 for not found."""
    with pytest.raises(NotFoundError):
        archive_payee(fake_payee_repo, USER_ID, UNKNOWN_ID)


def test_unarchive_payee_unarchives_the_users_payee(
    fake_database: FakeDatabase,
    fake_payee_repo: FakePayeeRepository,
) -> None:
    """DESIGN.md Archiving and Deleting: payees can be archived and unarchived."""
    payee = fake_database.archive_payee(fake_payee_repo.create(USER_ID, "Corner Store"))
    unarchive_payee(fake_payee_repo, USER_ID, payee.id)
    expected = replace(payee, archived_at=None)
    assert fake_database.payees == {payee.id: Owned(USER_ID, expected)}


def test_unarchive_payee_leaves_an_active_payee_unchanged(
    fake_database: FakeDatabase,
    fake_payee_repo: FakePayeeRepository,
) -> None:
    """DESIGN.md Lookup Resources: unarchiving an active record changes nothing."""
    payee = fake_payee_repo.create(USER_ID, "Corner Store")
    unarchive_payee(fake_payee_repo, USER_ID, payee.id)
    assert fake_database.payees == {payee.id: Owned(USER_ID, payee)}


def test_unarchive_payee_returns_an_active_payee_unchanged(
    fake_payee_repo: FakePayeeRepository,
) -> None:
    """DESIGN.md Lookup Resources: unarchiving returns the record."""
    payee = fake_payee_repo.create(USER_ID, "Corner Store")
    assert unarchive_payee(fake_payee_repo, USER_ID, payee.id) == payee


def test_unarchive_payee_raises_not_found_for_an_unknown_id(
    fake_payee_repo: FakePayeeRepository,
) -> None:
    """DESIGN.md Status Codes: 404 for not found."""
    with pytest.raises(NotFoundError):
        unarchive_payee(fake_payee_repo, USER_ID, UNKNOWN_ID)
