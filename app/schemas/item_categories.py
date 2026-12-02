"""Schemas for item categories."""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AfterValidator, Field

from app.domain.item_categories import ItemCategory, ItemCategoryWithLinks
from app.schemas.base import ApiModel, RequestBody
from app.schemas.fields import Name, Reference, reject_repeats
from app.schemas.problems import Problem
from app.schemas.transaction_categories import TransactionCategoryReference

# Declared unique in OpenAPI too, so clients know repeats are refused.
TransactionCategoryIds = Annotated[
    list[UUID],
    AfterValidator(reject_repeats),
    Field(json_schema_extra={"uniqueItems": True}),
]


class ItemCategoryCreateRequest(RequestBody):
    """An item category, as a request to create one sends it."""

    name: Name = Field(
        description="The category's name. Surrounding whitespace is trimmed, and"
        " it must then be 1 to 100 characters long, with no NUL character."
    )
    transaction_category_ids: TransactionCategoryIds = Field(
        min_length=1,
        description="The ids of the transaction categories to link the category"
        " to, at least one, each listed once. Each must be one of the current"
        " user's active transaction categories.",
    )


class ItemCategoryResponse(ApiModel):
    """An item category, as the API returns it."""

    id: UUID = Field(description="The category's id.")
    name: str = Field(description="The category's name.")
    archived_at: datetime | None = Field(
        description="When the category was archived, or null while it's active."
    )
    transaction_categories: list[TransactionCategoryReference] = Field(
        description="References to the active transaction categories the category"
        " is linked to,"
        " whether or not the category itself is archived, ordered by name"
        " ignoring case, then id. Each is active, so its `archivedAt` is null."
        " Empty while none of them is active."
    )

    @classmethod
    def from_item_category(cls, linked: ItemCategoryWithLinks) -> Self:
        """Build the response for an item category with its links.

        Args:
            linked: The item category, with the transaction categories it's
                linked to.

        Returns:
            The item category as the API returns it.
        """
        category = linked.category
        return cls(
            id=category.id,
            name=category.name,
            archived_at=category.archived_at,
            transaction_categories=[
                TransactionCategoryReference.from_reference(reference)
                for reference in linked.transaction_categories
            ],
        )


class ItemCategoryReference(Reference):
    """An item category, nested in another record or a problem."""

    @classmethod
    def from_item_category(cls, category: ItemCategory) -> Self:
        """Build the reference to a stored item category.

        Args:
            category: The item category.

        Returns:
            The item category as a nested reference.
        """
        return cls(id=category.id, name=category.name, archived_at=category.archived_at)


class ItemCategoryNameConflictProblem(Problem[Literal["/problems/name-conflict"]]):
    """A `/problems/name-conflict` problem for an item category's name."""

    existing: ItemCategoryReference = Field(
        description="The item category that already has the name, archived or not."
    )
