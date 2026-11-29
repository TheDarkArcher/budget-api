"""Business rules for tags."""

from uuid import UUID

from app.core.errors import NameConflictError, NotFoundError
from app.core.list_options import NameSort
from app.repositories.lists import LookupResourceCriteria, RecordPage
from app.repositories.tags import Tag, TagRepository


class TagNameConflictError(NameConflictError):
    """A name is already used by another of the user's tags."""

    def __init__(self, existing: Tag) -> None:
        """Name the tag that already has the name.

        Args:
            existing: The tag with the name.
        """
        super().__init__(f"name used by tag {existing.id}")
        self.existing = existing


def create_tag(tag_repo: TagRepository, user_id: UUID, name: str) -> Tag:
    """Create a tag for a user.

    Args:
        tag_repo: The repository to store the tag in.
        user_id: The id of the user who owns the tag.
        name: The tag's name.

    Returns:
        The new tag.

    Raises:
        TagNameConflictError: If the user has another tag with the name,
            ignoring case.
    """
    try:
        return tag_repo.create(user_id, name)
    except NameConflictError as error:
        raise name_conflict(tag_repo, user_id, name, error) from error


def get_tag(tag_repo: TagRepository, user_id: UUID, tag_id: UUID) -> Tag:
    """Find one of a user's tags.

    Args:
        tag_repo: The repository to look the tag up in.
        user_id: The id of the user who owns the tag.
        tag_id: The id of the tag to find.

    Returns:
        The tag.

    Raises:
        NotFoundError: If the user has no tag with that id, which includes
            another user's tag.
    """
    tag = tag_repo.get(user_id, tag_id)
    if tag is None:
        raise NotFoundError
    return tag


def list_tags(
    tag_repo: TagRepository,
    user_id: UUID,
    criteria: LookupResourceCriteria[NameSort],
) -> RecordPage[Tag]:
    """List one page of a user's tags.

    Args:
        tag_repo: The repository to list the tags from.
        user_id: The id of the user who owns the tags.
        criteria: Which of the tags to list, and which page of them.

    Returns:
        The tags on the page, and how many match in all.
    """
    return tag_repo.list(user_id, criteria)


def update_tag(tag_repo: TagRepository, user_id: UUID, tag_id: UUID, name: str) -> Tag:
    """Update one of a user's tags entirely, which only renames it.

    Args:
        tag_repo: The repository the tag is stored in.
        user_id: The id of the user who owns the tag.
        tag_id: The id of the tag to update.
        name: The tag's new name.

    Returns:
        The updated tag.

    Raises:
        NotFoundError: If the user has no tag with that id, which includes
            another user's tag.
        TagNameConflictError: If the user has another tag with the name,
            ignoring case.
    """
    try:
        updated = tag_repo.update(user_id, tag_id, name)
    except NameConflictError as error:
        raise name_conflict(tag_repo, user_id, name, error) from error
    if updated is None:
        raise NotFoundError
    return updated


def delete_tag(tag_repo: TagRepository, user_id: UUID, tag_id: UUID) -> None:
    """Delete one of a user's tags, removing it from its items.

    Args:
        tag_repo: The repository the tag is stored in.
        user_id: The id of the user who owns the tag.
        tag_id: The id of the tag to delete.

    Raises:
        NotFoundError: If the user has no tag with that id, which includes
            another user's tag.
    """
    if not tag_repo.delete(user_id, tag_id):
        raise NotFoundError


def name_conflict(
    tag_repo: TagRepository,
    user_id: UUID,
    name: str,
    error: NameConflictError,
) -> TagNameConflictError:
    """Name the tag a refused name belongs to.

    Args:
        tag_repo: The repository the tags are stored in.
        user_id: The id of the user who owns the tags.
        name: The name the repository refused.
        error: The repository's refusal.

    Returns:
        The conflict, naming the tag with the name.

    Raises:
        NameConflictError: The refusal itself, if no tag has the name, as one
            deleted since the refusal can't be named.
    """
    existing = tag_repo.get_by_name(user_id, name)
    if existing is None:
        raise error
    return TagNameConflictError(existing)
