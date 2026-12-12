"""Business rules for items and their sizes."""

from collections.abc import Sequence
from uuid import UUID

from app.core.errors import (
    ArchivedError,
    InvalidReferenceError,
    NameConflictError,
    NoSizeError,
    NotFoundError,
    ParentArchivedError,
)
from app.domain.items import (
    Item,
    ItemCriteria,
    ItemSize,
    ItemWithCategory,
    ItemWithDetails,
    Size,
)
from app.domain.lists import ArchivedFilter, RecordPage
from app.domain.references import Reference
from app.repositories.item_categories import ItemCategoryRepository
from app.repositories.items import ItemRepository
from app.repositories.tags import TagRepository


class ItemNameConflictError(NameConflictError):
    """A name is already used by another of the user's items.

    Archived items count.
    """

    def __init__(self, existing: Item, item_category: Reference) -> None:
        """Name the item that already has the name, and its item category.

        Args:
            existing: The item with the name.
            item_category: A reference to that item's item category.
        """
        super().__init__(f"name used by item {existing.id}")
        self.existing = existing
        self.item_category = item_category


class ItemParentArchivedError(ParentArchivedError):
    """An item can't be unarchived while its item category is archived."""

    def __init__(self, item_category: Reference) -> None:
        """Name the archived item category.

        Args:
            item_category: A reference to the item's item category.
        """
        super().__init__(f"item category {item_category.id} is archived")
        self.item_category = item_category


def create_item(
    item_repo: ItemRepository,
    item_category_repo: ItemCategoryRepository,
    tag_repo: TagRepository,
    user_id: UUID,
    name: str,
    item_category_id: UUID,
    sizes: Sequence[Size],
    tag_ids: Sequence[UUID],
) -> ItemWithDetails:
    """Create an active item for a user, in an item category, with its sizes and tags.

    The item category and tags are checked before the name.

    Args:
        item_repo: The repository to store the item, its sizes and the links to
            its tags in.
        item_category_repo: The repository to check the item category in.
        tag_repo: The repository to check the tags in.
        user_id: The id of the user who owns the item.
        name: The item's name.
        item_category_id: The id of the item's item category.
        sizes: The item's sizes, at least one, each once.
        tag_ids: The ids of the item's tags, each once.

    Returns:
        The new item, with its item category, sizes and tags.

    Raises:
        NoSizeError: If no size is given.
        InvalidReferenceError: If the item category is unknown, another user's
            or archived, or any tag is unknown or another user's, naming every
            one that is.
        ItemNameConflictError: If the user has another item with the name,
            ignoring case, archived or not.
    """
    if not sizes:
        raise NoSizeError
    _check_references(item_category_repo, tag_repo, user_id, item_category_id, tag_ids)
    try:
        item = item_repo.create(user_id, name, item_category_id)
    except NameConflictError as error:
        raise _name_conflict(
            item_repo, item_category_repo, user_id, name, error
        ) from error
    item_repo.set_sizes(user_id, item.id, sizes)
    item_repo.set_tags(user_id, item.id, tag_ids)
    return _with_details(item_repo, item_category_repo, user_id, item)


def get_item(
    item_repo: ItemRepository,
    item_category_repo: ItemCategoryRepository,
    user_id: UUID,
    item_id: UUID,
) -> ItemWithDetails:
    """Find one of a user's items, archived or not.

    Args:
        item_repo: The repository to look the item up in.
        item_category_repo: The repository to look its item category up in.
        user_id: The id of the user who owns the item.
        item_id: The id of the item to find.

    Returns:
        The item, with its item category, its sizes and its tags. The sizes are
        its active ones, or for an archived item the ones archived with it.

    Raises:
        NotFoundError: If the user has no item with that id, which includes
            another user's item.
    """
    item = item_repo.get(user_id, item_id)
    if item is None:
        raise NotFoundError
    return _with_details(item_repo, item_category_repo, user_id, item)


def list_items(
    item_repo: ItemRepository, user_id: UUID, criteria: ItemCriteria
) -> RecordPage[ItemWithCategory]:
    """List one page of a user's items, each with its item category.

    Args:
        item_repo: The repository to list the items from.
        user_id: The id of the user who owns the items.
        criteria: Which of the items to list, and which page of them.

    Returns:
        The items on the page, and how many match in all.
    """
    return item_repo.list(user_id, criteria)


def update_item(
    item_repo: ItemRepository,
    item_category_repo: ItemCategoryRepository,
    tag_repo: TagRepository,
    user_id: UUID,
    item_id: UUID,
    name: str,
    item_category_id: UUID,
    sizes: Sequence[Size],
    tag_ids: Sequence[UUID],
) -> ItemWithDetails:
    """Update one of a user's items entirely, including its sizes and tags.

    The item's own state is checked first, then the item category and tags,
    then the name. Sizes are matched by value and unit. An active size left out
    is deleted, or archived if a transaction line uses it, and a size the item
    has archived is unarchived.

    Args:
        item_repo: The repository the item, its sizes and the links to its tags
            are stored in.
        item_category_repo: The repository to check the item category in.
        tag_repo: The repository to check the tags in.
        user_id: The id of the user who owns the item.
        item_id: The id of the item to update.
        name: The item's new name.
        item_category_id: The id of the item's new item category.
        sizes: The item's new sizes, at least one, each once.
        tag_ids: The ids of the item's new tags, each once.

    Returns:
        The updated item, with its item category, sizes and tags.

    Raises:
        NotFoundError: If the user has no item with that id, which includes
            another user's item.
        ArchivedError: If the item is archived, whatever the new values are.
        NoSizeError: If no size is given.
        InvalidReferenceError: If the item category is unknown, another user's
            or archived, or any tag is unknown or another user's, naming every
            one that is.
        ItemNameConflictError: If the user has another item with the name,
            ignoring case, archived or not.
    """
    item = item_repo.get(user_id, item_id)
    if item is None:
        raise NotFoundError
    if item.archived_at is not None:
        raise ArchivedError
    if not sizes:
        raise NoSizeError
    _check_references(item_category_repo, tag_repo, user_id, item_category_id, tag_ids)
    try:
        updated = item_repo.update(user_id, item_id, name, item_category_id)
    except NameConflictError as error:
        raise _name_conflict(
            item_repo, item_category_repo, user_id, name, error
        ) from error
    # An item deleted since it was found is reported as not found.
    if updated is None:
        raise NotFoundError
    item_repo.set_sizes(user_id, item_id, sizes)
    item_repo.set_tags(user_id, item_id, tag_ids)
    return _with_details(item_repo, item_category_repo, user_id, updated)


def archive_item(
    item_repo: ItemRepository,
    item_category_repo: ItemCategoryRepository,
    user_id: UUID,
    item_id: UUID,
) -> ItemWithDetails:
    """Archive one of a user's items, with its active sizes.

    The sizes are archived at the item's archive time. An archived item is left
    unchanged, with no cascade.

    Args:
        item_repo: The repository the item and its sizes are stored in.
        item_category_repo: The repository to look its item category up in.
        user_id: The id of the user who owns the item.
        item_id: The id of the item to archive.

    Returns:
        The archived item, with its item category, the sizes archived with it
        and its tags.

    Raises:
        NotFoundError: If the user has no item with that id, which includes
            another user's item.
    """
    archived = item_repo.archive(user_id, item_id)
    # The repository archives only an active item, so any other is looked up.
    if archived is None:
        return get_item(item_repo, item_category_repo, user_id, item_id)
    item, archived_at = archived
    item_repo.archive_sizes(user_id, item_id, archived_at)
    return _with_details(item_repo, item_category_repo, user_id, item)


def unarchive_item(
    item_repo: ItemRepository,
    item_category_repo: ItemCategoryRepository,
    user_id: UUID,
    item_id: UUID,
) -> ItemWithDetails:
    """Unarchive one of a user's items, with the sizes archived with it.

    Only the sizes archived at the item's archive time are unarchived. An
    active item is left unchanged, with no cascade.

    Args:
        item_repo: The repository the item and its sizes are stored in.
        item_category_repo: The repository to look its item category up in.
        user_id: The id of the user who owns the item.
        item_id: The id of the item to unarchive.

    Returns:
        The active item, with its item category, sizes and tags.

    Raises:
        NotFoundError: If the user has no item with that id, which includes
            another user's item.
        ItemParentArchivedError: If the item is archived and its item category
            is archived too.
    """
    unarchived = item_repo.unarchive(user_id, item_id)
    if unarchived is not None:
        item, archived_at = unarchived
        item_repo.unarchive_sizes(user_id, item_id, archived_at)
        return _with_details(item_repo, item_category_repo, user_id, item)
    # The repository unarchives only an archived item in an active item
    # category, so any other is looked up to find out why.
    details = get_item(item_repo, item_category_repo, user_id, item_id)
    if details.item.archived_at is not None:
        raise ItemParentArchivedError(details.item_category)
    return details


def delete_item(item_repo: ItemRepository, user_id: UUID, item_id: UUID) -> None:
    """Delete one of a user's items, archived or not, with its sizes and tags.

    Args:
        item_repo: The repository the item is stored in.
        user_id: The id of the user who owns the item.
        item_id: The id of the item to delete.

    Raises:
        NotFoundError: If the user has no item with that id, which includes
            another user's item.
        InUseError: If a transaction line uses one of the item's sizes.
    """
    if not item_repo.delete(user_id, item_id):
        raise NotFoundError


def list_item_sizes(
    item_repo: ItemRepository, user_id: UUID, item_id: UUID, archived: ArchivedFilter
) -> tuple[ItemSize, ...]:
    """List the sizes of one of a user's items, archived or not.

    Args:
        item_repo: The repository the item and its sizes are stored in.
        user_id: The id of the user who owns the item.
        item_id: The id of the item.
        archived: Whether to list active sizes, archived sizes or both.

    Returns:
        The sizes, ordered by unit, in the unit list's order, then value.

    Raises:
        NotFoundError: If the user has no item with that id, which includes
            another user's item.
    """
    if item_repo.get(user_id, item_id) is None:
        raise NotFoundError
    return item_repo.list_sizes(user_id, item_id, archived)


def _with_details(
    item_repo: ItemRepository,
    item_category_repo: ItemCategoryRepository,
    user_id: UUID,
    item: Item,
) -> ItemWithDetails:
    """Put an item together with its item category, current sizes and tags.

    Args:
        item_repo: The repository the item's sizes and tags are stored in.
        item_category_repo: The repository the item category is stored in.
        user_id: The id of the user who owns the item.
        item: The item.

    Returns:
        The item, with its item category, sizes and tags.
    """
    return ItemWithDetails(
        item,
        _item_category_reference(item_category_repo, user_id, item),
        item_repo.current_sizes(user_id, item.id),
        item_repo.linked_tags(user_id, item.id),
    )


def _check_references(
    item_category_repo: ItemCategoryRepository,
    tag_repo: TagRepository,
    user_id: UUID,
    item_category_id: UUID,
    tag_ids: Sequence[UUID],
) -> None:
    """Check an item can be put in an item category and given tags.

    Args:
        item_category_repo: The repository to check the item category in.
        tag_repo: The repository to check the tags in.
        user_id: The id of the user who owns the item category and tags.
        item_category_id: The id of the item category.
        tag_ids: The ids of the tags.

    Raises:
        InvalidReferenceError: If the item category is unknown, another user's
            or archived, or any tag is unknown or another user's, naming every
            one that is.
    """
    invalid = tag_repo.invalid_ids(user_id, tag_ids)
    category = item_category_repo.get(user_id, item_category_id)
    if category is None or category.archived_at is not None:
        invalid |= {item_category_id}
    if invalid:
        raise InvalidReferenceError(invalid)


def _item_category_reference(
    item_category_repo: ItemCategoryRepository, user_id: UUID, item: Item
) -> Reference:
    """Refer to an item's item category.

    Args:
        item_category_repo: The repository the item category is stored in.
        user_id: The id of the user who owns the item.
        item: The item.

    Returns:
        A reference to the item's item category.

    Raises:
        NotFoundError: If the item category can't be found, which can't happen
            while the item exists, as an item category with items can't be
            deleted.
    """
    category = item_category_repo.get(user_id, item.item_category_id)
    if category is None:
        raise NotFoundError
    return Reference(
        id=category.id, name=category.name, archived_at=category.archived_at
    )


def _name_conflict(
    item_repo: ItemRepository,
    item_category_repo: ItemCategoryRepository,
    user_id: UUID,
    name: str,
    error: NameConflictError,
) -> ItemNameConflictError:
    """Name the item a refused name belongs to, and its item category.

    Args:
        item_repo: The repository the items are stored in.
        item_category_repo: The repository the item categories are stored in.
        user_id: The id of the user who owns the items.
        name: The name the repository refused.
        error: The repository's refusal.

    Returns:
        The conflict, naming the item with the name and its item category.

    Raises:
        NameConflictError: The refusal itself, if no item has the name, as one
            deleted since the refusal can't be named.
    """
    existing = item_repo.get_by_name(user_id, name)
    if existing is None:
        raise error
    return ItemNameConflictError(
        existing, _item_category_reference(item_category_repo, user_id, existing)
    )
