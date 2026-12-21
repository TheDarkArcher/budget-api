"""Tests for the tag business rules, with fake data access."""

import pytest
from fakes import (
    UNKNOWN_ID,
    USER_ID,
    FakeDatabase,
    FakeTagRepository,
)

from app.core.errors import NotFoundError
from app.services.tags import (
    TagNameConflictError,
    create_tag,
    delete_tag,
    get_tag,
    update_tag,
)

# ==============
# |   Create   |
# ==============


def test_create_tag_raises_name_conflict_naming_the_tag_with_the_name(
    fake_tag_repo: FakeTagRepository,
) -> None:
    existing = fake_tag_repo.create(USER_ID, "Dairy")
    with pytest.raises(TagNameConflictError) as raised:
        create_tag(fake_tag_repo, USER_ID, "dairy")
    assert raised.value.existing == existing


# ===========
# |   Get   |
# ===========


def test_get_tag_raises_not_found_for_an_unknown_id(
    fake_tag_repo: FakeTagRepository,
) -> None:
    with pytest.raises(NotFoundError):
        get_tag(fake_tag_repo, USER_ID, UNKNOWN_ID)


# ==============
# |   Update   |
# ==============


def test_update_tag_raises_not_found_for_an_unknown_id(
    fake_tag_repo: FakeTagRepository,
) -> None:
    with pytest.raises(NotFoundError):
        update_tag(fake_tag_repo, USER_ID, UNKNOWN_ID, "Dairy Free")


def test_update_tag_raises_name_conflict_naming_the_tag_with_the_name(
    fake_tag_repo: FakeTagRepository,
) -> None:
    existing = fake_tag_repo.create(USER_ID, "Organic")
    tag = fake_tag_repo.create(USER_ID, "Dairy")
    with pytest.raises(TagNameConflictError) as raised:
        update_tag(fake_tag_repo, USER_ID, tag.id, "organic")
    assert raised.value.existing == existing


# ==============
# |   Delete   |
# ==============


def test_delete_tag_removes_the_users_tag(
    fake_database: FakeDatabase, fake_tag_repo: FakeTagRepository
) -> None:
    tag = fake_tag_repo.create(USER_ID, "Dairy")
    delete_tag(fake_tag_repo, USER_ID, tag.id)
    assert fake_database.tags == {}


def test_delete_tag_raises_not_found_for_an_unknown_id(
    fake_tag_repo: FakeTagRepository,
) -> None:
    with pytest.raises(NotFoundError):
        delete_tag(fake_tag_repo, USER_ID, UNKNOWN_ID)
