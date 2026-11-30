"""A transaction category and its list criteria, as every layer sees them."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from app.domain.lists import LookupResourceCriteria, NameSort


class CategoryType(StrEnum):
    """Whether a transaction category is for income or expenses."""

    INCOME = "income"
    EXPENSE = "expense"


@dataclass(frozen=True)
class TransactionCategory:
    """A transaction category as stored.

    Attributes:
        id: The category's id.
        name: The category's name.
        type: Whether the category is for income or expenses.
        archived_at: When the category was archived, or ``None`` while it's
            active.
    """

    id: UUID
    name: str
    type: CategoryType
    archived_at: datetime | None


@dataclass(frozen=True, kw_only=True)
class TransactionCategoryCriteria(LookupResourceCriteria[NameSort]):
    """Which of a user's transaction categories to list, and which page of them.

    Attributes:
        category_type: The type every listed category must have, or ``None``
            to list both types.
    """

    category_type: CategoryType | None
