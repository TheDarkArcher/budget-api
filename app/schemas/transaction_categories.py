"""Schemas for transaction categories."""

from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import Field

from app.repositories.transaction_categories import CategoryType, TransactionCategory
from app.schemas.base import ApiModel, RequestBody
from app.schemas.fields import Name, Reference
from app.schemas.problems import Problem


class TransactionCategoryCreateRequest(RequestBody):
    """A transaction category, as a request to create one sends it."""

    name: Name = Field(
        description="The category's name. Surrounding whitespace is trimmed, and"
        " it must then be 1 to 100 characters long, with no NUL character."
    )
    type: CategoryType = Field(
        description="Whether the category is for income or expenses. It can't be"
        " changed once the category is created."
    )


class TransactionCategoryResponse(ApiModel):
    """A transaction category, as the API returns it."""

    id: UUID = Field(description="The category's id.")
    name: str = Field(description="The category's name.")
    type: CategoryType = Field(
        description="Whether the category is for income or expenses."
    )
    archived_at: datetime | None = Field(
        description="When the category was archived, or null while it's active."
    )

    @classmethod
    def from_transaction_category(cls, category: TransactionCategory) -> Self:
        """Build the response for a stored transaction category.

        Args:
            category: The transaction category.

        Returns:
            The transaction category as the API returns it.
        """
        return cls(
            id=category.id,
            name=category.name,
            type=category.type,
            archived_at=category.archived_at,
        )


class TransactionCategoryReference(Reference):
    """A transaction category, nested in another record or a problem."""

    type: CategoryType = Field(
        description="Whether the category is for income or expenses."
    )

    @classmethod
    def from_transaction_category(cls, category: TransactionCategory) -> Self:
        """Build the reference to a stored transaction category.

        Args:
            category: The transaction category.

        Returns:
            The transaction category as a nested reference.
        """
        return cls(
            id=category.id,
            name=category.name,
            archived_at=category.archived_at,
            type=category.type,
        )


class TransactionCategoryNameConflictProblem(
    Problem[Literal["/problems/name-conflict"]]
):
    """A `/problems/name-conflict` problem for a transaction category's name."""

    existing: TransactionCategoryReference = Field(
        description="The transaction category that already has the name, archived"
        " or not."
    )
