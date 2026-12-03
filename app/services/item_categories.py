"""Business rules for item categories."""

from collections.abc import Sequence
from uuid import UUID

from app.core.errors import (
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
    check_transaction_categories(
        transaction_category_repo, user_id, transaction_category_ids
    )
    try:
        category = item_category_repo.create(user_id, name)
    except NameConflictError as error:
        raise name_conflict(item_category_repo, user_id, name, error) from error
    item_category_repo.link_transaction_categories(
        category.id, transaction_category_ids
    )
    return with_links(item_category_repo, user_id, category)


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
    return with_links(item_category_repo, user_id, category)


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


def with_links(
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


def check_transaction_categories(
    transaction_category_repo: TransactionCategoryRepository,
    user_id: UUID,
    transaction_category_ids: Sequence[UUID],
) -> None:
    """Check an item category can be linked to the transaction categories.

    Args:
        transaction_category_repo: The repository to check the transaction
            categories in.
        user_id: The id of the user who owns the categories.
        transaction_category_ids: The ids of the transaction categories.

    Raises:
        NoLinkedCategoryError: If no transaction category is given.
        InvalidReferenceError: If any transaction category is unknown, another
            user's or archived, naming every one that is.
    """
    if not transaction_category_ids:
        raise NoLinkedCategoryError
    invalid = transaction_category_repo.invalid_ids(user_id, transaction_category_ids)
    if invalid:
        raise InvalidReferenceError(invalid)


def name_conflict(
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
