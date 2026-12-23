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
    fake_database: FakeDatabase,
    fake_tag_repo: FakeTagRepository,
) -> None:
    """DESIGN.md Errors: /problems/name-conflict carries existing, the clashing
    record.
    """
    expected_existing = fake_database.add_tag("Vegan")
    with pytest.raises(TagNameConflictError) as raised:
        create_tag(fake_tag_repo, USER_ID, "vegan")
    assert raised.value.existing == expected_existing


# ===========
# |   Get   |
# ===========


def test_get_tag_raises_not_found_for_an_unknown_id(
    fake_tag_repo: FakeTagRepository,
) -> None:
    """DESIGN.md Status Codes: 404 for not found."""
    with pytest.raises(NotFoundError):
        get_tag(fake_tag_repo, USER_ID, UNKNOWN_ID)


# ==============
# |   Update   |
# ==============


def test_update_tag_raises_not_found_for_an_unknown_id(
    fake_tag_repo: FakeTagRepository,
) -> None:
    """DESIGN.md Status Codes: 404 for not found."""
    with pytest.raises(NotFoundError):
        update_tag(fake_tag_repo, USER_ID, UNKNOWN_ID, "Dairy Free")


def test_update_tag_raises_name_conflict_naming_the_tag_with_the_name(
    fake_database: FakeDatabase,
    fake_tag_repo: FakeTagRepository,
) -> None:
    """DESIGN.md Errors: /problems/name-conflict carries existing, the clashing
    record.
    """
    expected_existing = fake_database.add_tag("Organic")
    tag = fake_database.add_tag("Dairy")
    with pytest.raises(TagNameConflictError) as raised:
        update_tag(fake_tag_repo, USER_ID, tag.id, "organic")
    assert raised.value.existing == expected_existing


# ==============
# |   Delete   |
# ==============


def test_delete_tag_removes_the_users_tag(
    fake_database: FakeDatabase, fake_tag_repo: FakeTagRepository
) -> None:
    """DESIGN.md Archiving and Deleting: tags are deleted rather than archived."""
    tag = fake_database.add_tag("Dairy")
    delete_tag(fake_tag_repo, USER_ID, tag.id)
    assert fake_database.tags == {}


def test_delete_tag_raises_not_found_for_an_unknown_id(
    fake_tag_repo: FakeTagRepository,
) -> None:
    """DESIGN.md Status Codes: 404 for not found."""
    with pytest.raises(NotFoundError):
        delete_tag(fake_tag_repo, USER_ID, UNKNOWN_ID)
