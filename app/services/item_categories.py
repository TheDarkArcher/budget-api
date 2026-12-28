"""Business rules for item categories."""

from collections.abc import Sequence
from uuid import UUID

from app.core.errors import (
    ArchivedError,
    InvalidReferenceError,
    NameConflictError,
    NoLinkedCategoryError,
    NotFoundError,
)
from app.domain.item_categories import (
    ItemCategory,
    ItemCategoryCriteria,
    ItemCategoryWithLinks,
)
from app.domain.lists import RecordPage
from app.repositories.item_categories import ItemCategoryRepository
from app.repositories.items import ItemRepository
from app.repositories.transaction_categories import TransactionCategoryRepository


class ItemCategoryNameConflictError(NameConflictError):
    """A name is already used by another of the user's item categories.

    Archived categories count.
    """

    def __init__(self, existing: ItemCategory) -> None:
        """Name the item category that already has the name.

        Args:
            existing: The category with the name.
        """
        super().__init__(f"name used by item category {existing.id}")
        self.existing = existing


def list_item_categories(
    item_category_repo: ItemCategoryRepository,
    user_id: UUID,
    criteria: ItemCategoryCriteria,
) -> RecordPage[ItemCategory]:
    """List one page of a user's item categories.

    Args:
        item_category_repo: The repository to list the categories from.
        user_id: The id of the user who owns the categories.
        criteria: Which of the categories to list, and which page of them.

    Returns:
        The categories on the page, and how many match in all.
    """
    return item_category_repo.list(user_id, criteria)


def create_item_category(
    item_category_repo: ItemCategoryRepository,
    transaction_category_repo: TransactionCategoryRepository,
    user_id: UUID,
    name: str,
    transaction_category_ids: Sequence[UUID],
) -> ItemCategoryWithLinks:
    """Create an active item category for a user, linked to transaction categories.

    The transaction categories are checked before the name.

    Args:
        item_category_repo: The repository to store the category and its links in.
        transaction_category_repo: The repository to check the transaction
            categories in.
        user_id: The id of the user who owns the category.
        name: The category's name.
        transaction_category_ids: The ids of the transaction categories to link
            it to, at least one, each once.

    Returns:
        The new category, with the transaction categories it's linked to.

    Raises:
        NoLinkedCategoryError: If no transaction category is given.
        InvalidReferenceError: If any transaction category is unknown, another
            user's or archived, naming every one that is.
        ItemCategoryNameConflictError: If the user has another item category
            with the name, ignoring case, archived or not.
    """
    _lock_and_check_transaction_categories(
        transaction_category_repo, user_id, transaction_category_ids
    )
    try:
        category = item_category_repo.create(user_id, name)
    except NameConflictError as error:
        raise _name_conflict(item_category_repo, user_id, name, error) from error
    item_category_repo.set_transaction_categories(
        user_id, category.id, transaction_category_ids
    )
    return _with_links(item_category_repo, user_id, category)


def get_item_category(
    item_category_repo: ItemCategoryRepository, user_id: UUID, category_id: UUID
) -> ItemCategoryWithLinks:
    """Find one of a user's item categories, archived or not.

    Args:
        item_category_repo: The repository to look the category up in.
        user_id: The id of the user who owns the category.
        category_id: The id of the category to find.

    Returns:
        The category, with the transaction categories it's linked to.

    Raises:
        NotFoundError: If the user has no category with that id, which
            includes another user's category.
    """
    category = item_category_repo.get(user_id, category_id)
    if category is None:
        raise NotFoundError
    return _with_links(item_category_repo, user_id, category)


def update_item_category(
    item_category_repo: ItemCategoryRepository,
    transaction_category_repo: TransactionCategoryRepository,
    user_id: UUID,
    category_id: UUID,
    name: str,
    transaction_category_ids: Sequence[UUID],
) -> ItemCategoryWithLinks:
    """Update one of a user's item categories entirely: its name and its links.

    The category's own state is checked first, then the transaction
    categories, then the name. Links to archived transaction categories are
    left as they are.

    Args:
        item_category_repo: The repository the category and its links are
            stored in.
        transaction_category_repo: The repository to check the transaction
            categories in.
        user_id: The id of the user who owns the category.
        category_id: The id of the category to update.
        name: The category's new name.
        transaction_category_ids: The ids of the active transaction categories
            to link it to, at least one, each once.

    Returns:
        The updated category, with the transaction categories it's linked to.

    Raises:
        NotFoundError: If the user has no category with that id, which
            includes another user's category.
        ArchivedError: If the category is archived, whatever the body holds.
        NoLinkedCategoryError: If no transaction category is given.
        InvalidReferenceError: If any transaction category is unknown, another
            user's or archived, naming every one that is.
        ItemCategoryNameConflictError: If the user has another item category
            with the name, ignoring case, archived or not.
    """
    category = item_category_repo.get(user_id, category_id)
    if category is None:
        raise NotFoundError
    if category.archived_at is not None:
        raise ArchivedError
    _lock_and_check_transaction_categories(
        transaction_category_repo, user_id, transaction_category_ids
    )
    try:
        updated = item_category_repo.update(user_id, category_id, name)
    except NameConflictError as error:
        raise _name_conflict(item_category_repo, user_id, name, error) from error
    # A category deleted since it was found is reported as not found.
    if updated is None:
        raise NotFoundError
    item_category_repo.set_transaction_categories(
        user_id, category_id, transaction_category_ids
    )
    return _with_links(item_category_repo, user_id, updated)


def delete_item_category(
    item_category_repo: ItemCategoryRepository, user_id: UUID, category_id: UUID
) -> None:
    """Delete one of a user's item categories, archived or not.

    Its transaction category links are deleted with it.

    Args:
        item_category_repo: The repository the category is stored in.
        user_id: The id of the user who owns the category.
        category_id: The id of the category to delete.

    Raises:
        NotFoundError: If the user has no category with that id, which
            includes another user's category.
        InUseError: If an item uses the category, archived or not.
    """
    if not item_category_repo.delete(user_id, category_id):
        raise NotFoundError


def archive_item_category(
    item_category_repo: ItemCategoryRepository,
    item_repo: ItemRepository,
    user_id: UUID,
    category_id: UUID,
) -> ItemCategoryWithLinks:
    """Archive one of a user's item categories, with its active items and sizes.

    The items and sizes are archived at the category's archive time. An
    archived category is left unchanged, with no cascade. Links are left as
    they are.

    Args:
        item_category_repo: The repository the category is stored in.
        item_repo: The repository the category's items are stored in.
        user_id: The id of the user who owns the category.
        category_id: The id of the category to archive.

    Returns:
        The archived category, with the transaction categories it's linked to.

    Raises:
        NotFoundError: If the user has no category with that id, which
            includes another user's category.
    """
    archived = item_category_repo.archive(user_id, category_id)
    # The repository archives only an active category, so any other is looked up.
    if archived is None:
        return get_item_category(item_category_repo, user_id, category_id)
    category, archived_at = archived
    item_repo.archive_in_category(user_id, category_id, archived_at)
    return _with_links(item_category_repo, user_id, category)


def unarchive_item_category(
    item_category_repo: ItemCategoryRepository,
    item_repo: ItemRepository,
    user_id: UUID,
    category_id: UUID,
) -> ItemCategoryWithLinks:
    """Unarchive one of a user's item categories, with what was archived with it.

    Only the items and sizes archived at the category's archive time are
    unarchived. An active category is left unchanged, with no cascade. Links
    are left as they are, so a category can be unarchived with none active.

    Args:
        item_category_repo: The repository the category is stored in.
        item_repo: The repository the category's items are stored in.
        user_id: The id of the user who owns the category.
        category_id: The id of the category to unarchive.

    Returns:
        The active category, with the transaction categories it's linked to.

    Raises:
        NotFoundError: If the user has no category with that id, which
            includes another user's category.
    """
    unarchived = item_category_repo.unarchive(user_id, category_id)
    # The repository unarchives only an archived category, so any other is
    # looked up.
    if unarchived is None:
        return get_item_category(item_category_repo, user_id, category_id)
    category, archived_at = unarchived
    item_repo.unarchive_in_category(user_id, category_id, archived_at)
    return _with_links(item_category_repo, user_id, category)


def _with_links(
    item_category_repo: ItemCategoryRepository, user_id: UUID, category: ItemCategory
) -> ItemCategoryWithLinks:
    """Pair an item category with the transaction categories its links apply to.

    Args:
        item_category_repo: The repository the category and its links are stored in.
        user_id: The id of the user who owns the category.
        category: The item category.

    Returns:
        The category, with the transaction categories it's linked to.
    """
    return ItemCategoryWithLinks(
        category, item_category_repo.linked_transaction_categories(user_id, category.id)
    )


def _lock_and_check_transaction_categories(
    transaction_category_repo: TransactionCategoryRepository,
    user_id: UUID,
    transaction_category_ids: Sequence[UUID],
) -> None:
    """Lock a user's transaction categories, and check the ones to be linked.

    They're locked first so that none can be archived or deleted between the check
    and the links being stored. Call it before writing the item category, which
    comes after them in the lock order.

    Args:
        transaction_category_repo: The repository to lock and check the
            transaction categories in.
        user_id: The id of the user who owns the categories.
        transaction_category_ids: The ids of the transaction categories to link.

    Raises:
        NoLinkedCategoryError: If no transaction category is given.
        InvalidReferenceError: If any transaction category is unknown, another
            user's or archived, naming every one that is.
    """
    if not transaction_category_ids:
        raise NoLinkedCategoryError
    transaction_category_repo.lock_all(user_id)
    invalid = transaction_category_repo.invalid_ids(user_id, transaction_category_ids)
    if invalid:
        raise InvalidReferenceError(invalid)


def _name_conflict(
    item_category_repo: ItemCategoryRepository,
    user_id: UUID,
    name: str,
    error: NameConflictError,
) -> ItemCategoryNameConflictError:
    """Name the item category a refused name belongs to.

    Args:
        item_category_repo: The repository the categories are stored in.
        user_id: The id of the user who owns the categories.
        name: The name the repository refused.
        error: The repository's refusal.

    Returns:
        The conflict, naming the category with the name.

    Raises:
        NameConflictError: The refusal itself, if no category has the name,
            as one deleted since the refusal can't be named.
    """
    existing = item_category_repo.get_by_name(user_id, name)
    if existing is None:
        raise error
    return ItemCategoryNameConflictError(existing)
