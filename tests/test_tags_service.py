"""Tests for the tag business rules, with fake data access."""

from uuid import UUID

import pytest
from fakes import FakeTagRepository

from app.core.errors import NotFoundError
from app.core.list_options import ArchivedFilter, NameSort, SortOrder
from app.repositories.lists import LookupResourceCriteria, RecordPage
from app.repositories.tags import Tag
from app.services.tags import (
    TagNameConflictError,
    create_tag,
    delete_tag,
    get_tag,
    list_tags,
    update_tag,
)

# ============================
# |   Helpers and fixtures   |
# ============================


USER_ID = UUID("0192f0c4-0000-7000-8000-000000000001")
OTHER_USER_ID = UUID("0192f0c4-0000-7000-8000-000000000002")
UNKNOWN_ID = UUID("0192f0c4-0000-7000-8000-0000000000ff")
CRITERIA = LookupResourceCriteria(
    q="free",
    archived=ArchivedFilter.ALL,
    sort=NameSort.NAME,
    order=SortOrder.DESC,
    page=2,
    page_size=10,
)


# ==============
# |   Create   |
# ==============


def test_create_tag_stores_a_tag_for_the_user(
    fake_tag_repo: FakeTagRepository,
) -> None:
    tag = create_tag(fake_tag_repo, USER_ID, "Dairy")
    assert fake_tag_repo.tags == {tag.id: (USER_ID, Tag(id=tag.id, name="Dairy"))}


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


def test_get_tag_returns_the_users_tag(fake_tag_repo: FakeTagRepository) -> None:
    created = fake_tag_repo.create(USER_ID, "Dairy")
    assert get_tag(fake_tag_repo, USER_ID, created.id) == created


def test_get_tag_raises_not_found_for_another_users_tag(
    fake_tag_repo: FakeTagRepository,
) -> None:
    created = fake_tag_repo.create(OTHER_USER_ID, "Dairy")
    with pytest.raises(NotFoundError):
        get_tag(fake_tag_repo, USER_ID, created.id)


def test_get_tag_raises_not_found_for_an_unknown_id(
    fake_tag_repo: FakeTagRepository,
) -> None:
    with pytest.raises(NotFoundError):
        get_tag(fake_tag_repo, USER_ID, UNKNOWN_ID)


# ============
# |   List   |
# ============


def test_list_tags_returns_the_repositorys_page_for_the_users_criteria(
    fake_tag_repo: FakeTagRepository,
) -> None:
    tag = fake_tag_repo.create(USER_ID, "Dairy")
    fake_tag_repo.create(OTHER_USER_ID, "Organic")
    assert list_tags(fake_tag_repo, USER_ID, CRITERIA) == RecordPage([tag], 1)
    assert fake_tag_repo.list_criteria == CRITERIA


# ==============
# |   Update   |
# ==============


def test_update_tag_renames_the_users_tag(fake_tag_repo: FakeTagRepository) -> None:
    tag = fake_tag_repo.create(USER_ID, "Dairy")
    renamed = update_tag(fake_tag_repo, USER_ID, tag.id, "Dairy Free")
    assert renamed == Tag(id=tag.id, name="Dairy Free")
    assert fake_tag_repo.tags == {tag.id: (USER_ID, renamed)}


def test_update_tag_raises_not_found_for_another_users_tag(
    fake_tag_repo: FakeTagRepository,
) -> None:
    tag = fake_tag_repo.create(OTHER_USER_ID, "Dairy")
    with pytest.raises(NotFoundError):
        update_tag(fake_tag_repo, USER_ID, tag.id, "Dairy Free")
    assert fake_tag_repo.tags == {tag.id: (OTHER_USER_ID, tag)}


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


def test_delete_tag_removes_the_users_tag(fake_tag_repo: FakeTagRepository) -> None:
    tag = fake_tag_repo.create(USER_ID, "Dairy")
    delete_tag(fake_tag_repo, USER_ID, tag.id)
    assert fake_tag_repo.tags == {}


def test_delete_tag_raises_not_found_for_another_users_tag(
    fake_tag_repo: FakeTagRepository,
) -> None:
    tag = fake_tag_repo.create(OTHER_USER_ID, "Dairy")
    with pytest.raises(NotFoundError):
        delete_tag(fake_tag_repo, USER_ID, tag.id)
    assert fake_tag_repo.tags == {tag.id: (OTHER_USER_ID, tag)}
