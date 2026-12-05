"""Business rules for transaction categories."""

from uuid import UUID

from app.core.errors import ArchivedError, NameConflictError, NotFoundError
from app.domain.lists import RecordPage
from app.domain.transaction_categories import (
    CategoryType,
    TransactionCategory,
    TransactionCategoryCriteria,
)
from app.repositories.transaction_categories import TransactionCategoryRepository


class TransactionCategoryNameConflictError(NameConflictError):
    """A name is already used by another of the user's transaction categories.

    Archived categories count.
    """

    def __init__(self, existing: TransactionCategory) -> None:
        """Name the transaction category that already has the name.

        Args:
            existing: The category with the name.
        """
        super().__init__(f"name used by transaction category {existing.id}")
        self.existing = existing


def create_transaction_category(
    transaction_category_repo: TransactionCategoryRepository,
    user_id: UUID,
    name: str,
    category_type: CategoryType,
) -> TransactionCategory:
    """Create an active transaction category for a user.

    Args:
        transaction_category_repo: The repository to store the category in.
        user_id: The id of the user who owns the category.
        name: The category's name.
        category_type: Whether the category is for income or expenses.

    Returns:
        The new category.

    Raises:
        TransactionCategoryNameConflictError: If the user has another
            category with the name, ignoring case, archived or not.
    """
    try:
        return transaction_category_repo.create(user_id, name, category_type)
    except NameConflictError as error:
        raise _name_conflict(transaction_category_repo, user_id, name, error) from error


def get_transaction_category(
    transaction_category_repo: TransactionCategoryRepository,
    user_id: UUID,
    category_id: UUID,
) -> TransactionCategory:
    """Find one of a user's transaction categories, archived or not.

    Args:
        transaction_category_repo: The repository to look the category up in.
        user_id: The id of the user who owns the category.
        category_id: The id of the category to find.

    Returns:
        The category.

    Raises:
        NotFoundError: If the user has no category with that id, which
            includes another user's category.
    """
    category = transaction_category_repo.get(user_id, category_id)
    if category is None:
        raise NotFoundError
    return category


def list_transaction_categories(
    transaction_category_repo: TransactionCategoryRepository,
    user_id: UUID,
    criteria: TransactionCategoryCriteria,
) -> RecordPage[TransactionCategory]:
    """List one page of a user's transaction categories.

    Args:
        transaction_category_repo: The repository to list the categories from.
        user_id: The id of the user who owns the categories.
        criteria: Which of the categories to list, and which page of them.

    Returns:
        The categories on the page, and how many match in all.
    """
    return transaction_category_repo.list(user_id, criteria)


def update_transaction_category(
    transaction_category_repo: TransactionCategoryRepository,
    user_id: UUID,
    category_id: UUID,
    name: str,
) -> TransactionCategory:
    """Update one of a user's transaction categories entirely, which renames it.

    Its type can't be changed, so a rename is the whole update.

    Args:
        transaction_category_repo: The repository the category is stored in.
        user_id: The id of the user who owns the category.
        category_id: The id of the category to update.
        name: The category's new name.

    Returns:
        The updated category.

    Raises:
        NotFoundError: If the user has no category with that id, which
            includes another user's category.
        ArchivedError: If the category is archived, whatever the new name.
        TransactionCategoryNameConflictError: If the user has another
            category with the name, ignoring case, archived or not.
    """
    category = get_transaction_category(transaction_category_repo, user_id, category_id)
    if category.archived_at is not None:
        raise ArchivedError
    try:
        updated = transaction_category_repo.update(user_id, category_id, name)
    except NameConflictError as error:
        raise _name_conflict(transaction_category_repo, user_id, name, error) from error
    # A category deleted since it was found is reported as not found.
    if updated is None:
        raise NotFoundError
    return updated


def archive_transaction_category(
    transaction_category_repo: TransactionCategoryRepository,
    user_id: UUID,
    category_id: UUID,
) -> TransactionCategory:
    """Archive a user's transaction category, leaving an archived one unchanged.

    Its item category links are left in place, and apply again once it's
    unarchived.

    Args:
        transaction_category_repo: The repository the category is stored in.
        user_id: The id of the user who owns the category.
        category_id: The id of the category to archive.

    Returns:
        The archived category.

    Raises:
        NotFoundError: If the user has no category with that id, which
            includes another user's category.
    """
    archived = transaction_category_repo.archive(user_id, category_id)
    # The repository archives only an active category, so any other is looked up.
    return archived or get_transaction_category(
        transaction_category_repo, user_id, category_id
    )


def unarchive_transaction_category(
    transaction_category_repo: TransactionCategoryRepository,
    user_id: UUID,
    category_id: UUID,
) -> TransactionCategory:
    """Unarchive a user's transaction category, leaving an active one unchanged.

    Its item category links are left in place.

    Args:
        transaction_category_repo: The repository the category is stored in.
        user_id: The id of the user who owns the category.
        category_id: The id of the category to unarchive.

    Returns:
        The active category.

    Raises:
        NotFoundError: If the user has no category with that id, which
            includes another user's category.
    """
    unarchived = transaction_category_repo.unarchive(user_id, category_id)
    # The repository unarchives only an archived category, so any other is
    # looked up.
    return unarchived or get_transaction_category(
        transaction_category_repo, user_id, category_id
    )


def delete_transaction_category(
    transaction_category_repo: TransactionCategoryRepository,
    user_id: UUID,
    category_id: UUID,
) -> None:
    """Delete one of a user's transaction categories, archived or not.

    Its item category links are deleted with it.

    Args:
        transaction_category_repo: The repository the category is stored in.
        user_id: The id of the user who owns the category.
        category_id: The id of the category to delete.

    Raises:
        NotFoundError: If the user has no category with that id, which
            includes another user's category.
        InUseError: If a transaction uses the category, or, when nothing
            does, the category is active and has an active link to an active
            item category.
    """
    if not transaction_category_repo.delete(user_id, category_id):
        raise NotFoundError


def _name_conflict(
    transaction_category_repo: TransactionCategoryRepository,
    user_id: UUID,
    name: str,
    error: NameConflictError,
) -> TransactionCategoryNameConflictError:
    """Name the transaction category a refused name belongs to.

    Args:
        transaction_category_repo: The repository the categories are stored in.
        user_id: The id of the user who owns the categories.
        name: The name the repository refused.
        error: The repository's refusal.

    Returns:
        The conflict, naming the category with the name.

    Raises:
        NameConflictError: The refusal itself, if no category has the name,
            as one deleted since the refusal can't be named.
    """
    existing = transaction_category_repo.get_by_name(user_id, name)
    if existing is None:
        raise error
    return TransactionCategoryNameConflictError(existing)
