"""Schemas for items and their sizes."""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AfterValidator, ConfigDict, Field

from app.domain.items import Item, ItemSize, ItemWithDetails, Size, SizeUnit
from app.schemas.base import ApiModel, RequestBody
from app.schemas.fields import DecimalString, Name, Reference, reject_repeats
from app.schemas.item_categories import ItemCategoryReference
from app.schemas.problems import Problem
from app.schemas.tags import TagReference


class SizeRequest(RequestBody):
    """One of an item's sizes, as a request to create or update an item sends it."""

    # Frozen so sizes can be compared for repeats, with values compared as
    # numbers.
    model_config = ConfigDict(frozen=True)

    value: DecimalString = Field(
        gt=0,
        max_digits=12,
        decimal_places=2,
        description="The size's value, such as `500`. It must be more than 0,"
        " with at most 12 digits, 2 of them after the decimal point.",
    )
    unit: SizeUnit = Field(description="The size's unit.")

    def size(self) -> Size:
        """Return the size this request names.

        Returns:
            The size's value and unit.
        """
        return Size(self.value, self.unit)


# Declared unique in OpenAPI too, so clients know repeats are refused.
Sizes = Annotated[
    list[SizeRequest],
    AfterValidator(reject_repeats),
    Field(json_schema_extra={"uniqueItems": True}),
]
TagIds = Annotated[
    list[UUID],
    AfterValidator(reject_repeats),
    Field(json_schema_extra={"uniqueItems": True}),
]


class ItemCreateRequest(RequestBody):
    """An item, as a request to create one sends it."""

    name: Name = Field(
        description="The item's name. Surrounding whitespace is trimmed, and it"
        " must then be 1 to 100 characters long, with no NUL character."
    )
    item_category_id: UUID = Field(
        description="The id of the item's item category, one of the current"
        " user's active item categories."
    )
    sizes: Sizes = Field(
        min_length=1,
        description="The sizes the item can be bought in, at least one. A size is"
        " identified by its value and unit, with values compared as numbers, so"
        " `500` and `500.00` are the same size and can't both be listed.",
    )
    tag_ids: TagIds = Field(
        default=[],
        description="The ids of the item's tags, each listed once and each one of"
        " the current user's tags. Left out, the item has no tags.",
    )


class ItemSizeResponse(ApiModel):
    """One of an item's sizes, as the API returns it."""

    id: UUID = Field(description="The size's id.")
    value: DecimalString = Field(
        description="The size's value, without trailing zeros, such as `500`."
    )
    unit: SizeUnit = Field(description="The size's unit.")
    archived_at: datetime | None = Field(
        description="When the size was archived, or null while it's active."
    )

    @classmethod
    def from_item_size(cls, size: ItemSize) -> Self:
        """Build the response for a stored size.

        Args:
            size: The size.

        Returns:
            The size as the API returns it.
        """
        return cls(
            id=size.id, value=size.value, unit=size.unit, archived_at=size.archived_at
        )


class ItemResponse(ApiModel):
    """An item, as the API returns it."""

    id: UUID = Field(description="The item's id.")
    name: str = Field(description="The item's name.")
    archived_at: datetime | None = Field(
        description="When the item was archived, or null while it's active."
    )
    item_category: ItemCategoryReference = Field(
        description="A reference to the item's item category."
    )
    sizes: list[ItemSizeResponse] = Field(
        description="The item's active sizes, or for an archived item the sizes"
        " archived with it, ordered by unit, in the order the unit list gives,"
        " then by value."
    )
    tags: list[TagReference] = Field(
        description="The item's tags, ordered by name ignoring case, then by id."
    )

    @classmethod
    def from_item(cls, details: ItemWithDetails) -> Self:
        """Build the response for an item with its item category, sizes and tags.

        Args:
            details: The item, with its item category, sizes and tags.

        Returns:
            The item as the API returns it.
        """
        item = details.item
        return cls(
            id=item.id,
            name=item.name,
            archived_at=item.archived_at,
            item_category=ItemCategoryReference.from_reference(details.item_category),
            sizes=[ItemSizeResponse.from_item_size(size) for size in details.sizes],
            tags=[TagReference.from_tag(tag) for tag in details.tags],
        )


class ItemReference(Reference):
    """An item, nested in another record or a problem."""

    @classmethod
    def from_item(cls, item: Item) -> Self:
        """Build the reference to a stored item.

        Args:
            item: The item.

        Returns:
            The item as a nested reference.
        """
        return cls(id=item.id, name=item.name, archived_at=item.archived_at)


class ItemNameConflictProblem(Problem[Literal["/problems/name-conflict"]]):
    """A `/problems/name-conflict` problem for an item's name."""

    existing: ItemReference = Field(
        description="The item that already has the name, archived or not."
    )
    item_category: ItemCategoryReference = Field(
        description="The item category of the item that already has the name."
    )
