"""Tests for the payee business rules, with fake data access."""

from dataclasses import replace

import pytest
from fakes import (
    OTHER_USER_ID,
    UNKNOWN_ID,
    USER_ID,
    FakeDatabase,
    FakePayeeRepository,
    Owned,
)

from app.core.errors import ArchivedError, NotFoundError
from app.domain.lists import (
    ArchivedFilter,
    LookupResourceCriteria,
    NameSort,
    RecordPage,
    SortOrder,
)
from app.domain.payees import Payee
from app.services.payees import (
    PayeeNameConflictError,
    archive_payee,
    create_payee,
    delete_payee,
    get_payee,
    list_payees,
    unarchive_payee,
    update_payee,
)

# ============================
# |   Helpers and fixtures   |
# ============================


CRITERIA = LookupResourceCriteria(
    q="store",
    archived=ArchivedFilter.ALL,
    sort=NameSort.NAME,
    order=SortOrder.DESC,
    page=2,
    page_size=10,
)


# ==============
# |   Create   |
# ==============


def test_create_payee_stores_an_active_payee_for_the_user(
    fake_database: FakeDatabase,
    fake_payee_repo: FakePayeeRepository,
) -> None:
    payee = create_payee(fake_payee_repo, USER_ID, "Corner Store")
    assert fake_database.payees == {
        payee.id: Owned(
            USER_ID, Payee(id=payee.id, name="Corner Store", archived_at=None)
        )
    }


def test_create_payee_raises_name_conflict_naming_the_payee_with_the_name(
    fake_payee_repo: FakePayeeRepository,
) -> None:
    existing = fake_payee_repo.create(USER_ID, "Corner Store")
    with pytest.raises(PayeeNameConflictError) as raised:
        create_payee(fake_payee_repo, USER_ID, "corner store")
    assert raised.value.existing == existing


# ===========
# |   Get   |
# ===========


def test_get_payee_returns_the_users_payee(
    fake_payee_repo: FakePayeeRepository,
) -> None:
    created = fake_payee_repo.create(USER_ID, "Corner Store")
    assert get_payee(fake_payee_repo, USER_ID, created.id) == created


def test_get_payee_raises_not_found_for_another_users_payee(
    fake_payee_repo: FakePayeeRepository,
) -> None:
    created = fake_payee_repo.create(OTHER_USER_ID, "Corner Store")
    with pytest.raises(NotFoundError):
        get_payee(fake_payee_repo, USER_ID, created.id)


def test_get_payee_raises_not_found_for_an_unknown_id(
    fake_payee_repo: FakePayeeRepository,
) -> None:
    with pytest.raises(NotFoundError):
        get_payee(fake_payee_repo, USER_ID, UNKNOWN_ID)


# ============
# |   List   |
# ============


def test_list_payees_returns_the_repositorys_page_for_the_users_criteria(
    fake_payee_repo: FakePayeeRepository,
) -> None:
    payee = fake_payee_repo.create(USER_ID, "Corner Store")
    fake_payee_repo.create(OTHER_USER_ID, "Supermarket")
    assert list_payees(fake_payee_repo, USER_ID, CRITERIA) == RecordPage([payee], 1)
    assert fake_payee_repo.list_criteria == CRITERIA


# ==============
# |   Update   |
# ==============


def test_update_payee_renames_the_users_payee(
    fake_database: FakeDatabase,
    fake_payee_repo: FakePayeeRepository,
) -> None:
    payee = fake_payee_repo.create(USER_ID, "Corner Store")
    renamed = update_payee(fake_payee_repo, USER_ID, payee.id, "Corner Shop")
    expected = Payee(id=payee.id, name="Corner Shop", archived_at=None)
    assert renamed == expected
    assert fake_database.payees == {payee.id: Owned(USER_ID, expected)}


def test_update_payee_raises_not_found_for_another_users_payee(
    fake_payee_repo: FakePayeeRepository,
) -> None:
    payee = fake_payee_repo.create(OTHER_USER_ID, "Corner Store")
    with pytest.raises(NotFoundError):
        update_payee(fake_payee_repo, USER_ID, payee.id, "Corner Shop")


def test_update_payee_raises_archived_for_an_archived_payee_even_if_the_name_is_used(
    fake_database: FakeDatabase,
    fake_payee_repo: FakePayeeRepository,
) -> None:
    fake_payee_repo.create(USER_ID, "Supermarket")
    payee = fake_database.archive_payee(fake_payee_repo.create(USER_ID, "Corner Store"))
    with pytest.raises(ArchivedError):
        update_payee(fake_payee_repo, USER_ID, payee.id, "Supermarket")


def test_update_payee_raises_name_conflict_naming_the_payee_with_the_name(
    fake_payee_repo: FakePayeeRepository,
) -> None:
    existing = fake_payee_repo.create(USER_ID, "Supermarket")
    payee = fake_payee_repo.create(USER_ID, "Corner Store")
    with pytest.raises(PayeeNameConflictError) as raised:
        update_payee(fake_payee_repo, USER_ID, payee.id, "supermarket")
    assert raised.value.existing == existing


# =============================
# |   Archive and unarchive   |
# =============================


def test_archive_payee_archives_the_users_payee(
    fake_database: FakeDatabase,
    fake_payee_repo: FakePayeeRepository,
) -> None:
    payee = fake_payee_repo.create(USER_ID, "Corner Store")
    archived = archive_payee(fake_payee_repo, USER_ID, payee.id)
    expected = replace(payee, archived_at=fake_database.now)
    assert archived == expected
    assert fake_database.payees == {payee.id: Owned(USER_ID, expected)}


def test_archive_payee_leaves_an_archived_payee_unchanged(
    fake_database: FakeDatabase,
    fake_payee_repo: FakePayeeRepository,
) -> None:
    payee = fake_database.archive_payee(fake_payee_repo.create(USER_ID, "Corner Store"))
    assert archive_payee(fake_payee_repo, USER_ID, payee.id) == payee
    assert fake_database.payees == {payee.id: Owned(USER_ID, payee)}


def test_archive_payee_raises_not_found_for_another_users_payee(
    fake_payee_repo: FakePayeeRepository,
) -> None:
    payee = fake_payee_repo.create(OTHER_USER_ID, "Corner Store")
    with pytest.raises(NotFoundError):
        archive_payee(fake_payee_repo, USER_ID, payee.id)


def test_unarchive_payee_unarchives_the_users_payee(
    fake_database: FakeDatabase,
    fake_payee_repo: FakePayeeRepository,
) -> None:
    payee = fake_database.archive_payee(fake_payee_repo.create(USER_ID, "Corner Store"))
    unarchived = unarchive_payee(fake_payee_repo, USER_ID, payee.id)
    expected = replace(payee, archived_at=None)
    assert unarchived == expected
    assert fake_database.payees == {payee.id: Owned(USER_ID, expected)}


def test_unarchive_payee_leaves_an_active_payee_unchanged(
    fake_database: FakeDatabase,
    fake_payee_repo: FakePayeeRepository,
) -> None:
    payee = fake_payee_repo.create(USER_ID, "Corner Store")
    assert unarchive_payee(fake_payee_repo, USER_ID, payee.id) == payee
    assert fake_database.payees == {payee.id: Owned(USER_ID, payee)}


def test_unarchive_payee_raises_not_found_for_another_users_payee(
    fake_database: FakeDatabase,
    fake_payee_repo: FakePayeeRepository,
) -> None:
    payee = fake_database.archive_payee(
        fake_payee_repo.create(OTHER_USER_ID, "Corner Store")
    )
    with pytest.raises(NotFoundError):
        unarchive_payee(fake_payee_repo, USER_ID, payee.id)


# ==============
# |   Delete   |
# ==============


def test_delete_payee_removes_the_users_payee(
    fake_database: FakeDatabase,
    fake_payee_repo: FakePayeeRepository,
) -> None:
    payee = fake_payee_repo.create(USER_ID, "Corner Store")
    delete_payee(fake_payee_repo, USER_ID, payee.id)
    assert fake_database.payees == {}


def test_delete_payee_raises_not_found_for_another_users_payee(
    fake_database: FakeDatabase,
    fake_payee_repo: FakePayeeRepository,
) -> None:
    payee = fake_payee_repo.create(OTHER_USER_ID, "Corner Store")
    with pytest.raises(NotFoundError):
        delete_payee(fake_payee_repo, USER_ID, payee.id)
    assert fake_database.payees == {payee.id: Owned(OTHER_USER_ID, payee)}
