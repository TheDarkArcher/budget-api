"""Business rules for users."""

from uuid import UUID

from app.domain.transaction_categories import CategoryType
from app.domain.users import User
from app.repositories.item_categories import ItemCategoryRepository
from app.repositories.transaction_categories import TransactionCategoryRepository
from app.repositories.users import UserRepository

DEFAULT_TRANSACTION_CATEGORIES: dict[str, CategoryType] = {
    "Salary": CategoryType.INCOME,
    "Groceries": CategoryType.EXPENSE,
    "Rent": CategoryType.EXPENSE,
    "Bills": CategoryType.EXPENSE,
}

DEFAULT_ITEM_CATEGORIES = (
    "Food & Drink",
    "Household",
    "Personal Care",
    "General / Other",
)

# The item categories allowed under each default transaction category.
DEFAULT_CATEGORY_LINKS: dict[str, tuple[str, ...]] = {
    "Salary": ("General / Other",),
    "Groceries": ("Food & Drink", "Household", "Personal Care"),
    "Rent": ("General / Other",),
    "Bills": ("Household", "General / Other"),
}


def provision_user(
    item_category_repo: ItemCategoryRepository,
    transaction_category_repo: TransactionCategoryRepository,
    user_id: UUID,
) -> None:
    """Create a new user's default categories and the links between them.

    Writes through the given repositories, so it is part of the database
    transaction they share: if anything fails, none of the defaults are kept.

    Args:
        item_category_repo: The repository to create the item categories and
            their transaction category links with.
        transaction_category_repo: The repository to create the transaction
            categories with.
        user_id: The id of the user to provision, who must already exist.
    """
    transaction_category_ids_by_item_category: dict[str, list[UUID]] = {
        item_category_name: [] for item_category_name in DEFAULT_ITEM_CATEGORIES
    }
    for (
        transaction_category_name,
        category_type,
    ) in DEFAULT_TRANSACTION_CATEGORIES.items():
        transaction_category = transaction_category_repo.create(
            user_id, transaction_category_name, category_type
        )
        for item_category_name in DEFAULT_CATEGORY_LINKS[transaction_category_name]:
            transaction_category_ids_by_item_category[item_category_name].append(
                transaction_category.id
            )
    for item_category_name in DEFAULT_ITEM_CATEGORIES:
        item_category = item_category_repo.create(user_id, item_category_name)
        item_category_repo.set_transaction_categories(
            user_id,
            item_category.id,
            transaction_category_ids_by_item_category[item_category_name],
        )


def get_user(user_repo: UserRepository, user_id: UUID) -> User | None:
    """Find a user by id.

    Args:
        user_repo: The repository to look the user up in.
        user_id: The id of the user to find.

    Returns:
        The user, or ``None`` if no user has that id.
    """
    return user_repo.get(user_id)
