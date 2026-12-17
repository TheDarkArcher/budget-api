"""Schemas for items and their sizes."""

from collections.abc import Iterable
from dataclasses import asdict
from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AfterValidator, ConfigDict, Field

from app.domain.items import (
    Item,
    ItemCriteria,
    ItemSize,
    ItemSort,
    ItemWithCategory,
    ItemWithDetails,
    Size,
    SizeUnit,
)
from app.domain.lists import ArchivedFilter
from app.schemas.base import ApiModel, RequestBody
from app.schemas.fields import (
    DECIMAL_WHITESPACE,
    DecimalString,
    Name,
    Reference,
    drop_null_branch,
    extend_descriptions,
    reject_repeats,
)
from app.schemas.item_categories import ItemCategoryReference
from app.schemas.pagination import ArchivableLookupResourceParameters, Page
from app.schemas.problems import ProblemBase
from app.schemas.tags import TagReference

# A size value the server accepts: above 0, with at most 10 whole digits and
# 2 decimal places besides leading and trailing zeros, and with the whitespace
# the server trims around it. The pattern only documents the limits; the
# field's constraints check them.
SIZE_VALUE_PATTERN = (
    rf"^[{DECIMAL_WHITESPACE}]*"
    r"(0*[1-9][0-9]{0,9}(\.[0-9]{1,2}0*)?|0+\.([1-9][0-9]?|0[1-9])0*)"
    rf"[{DECIMAL_WHITESPACE}]*$"
)


class SizeRequest(RequestBody):
    """One of an item's sizes, as a request to create or update an item sends it."""

    # Frozen so sizes can be compared for repeats, with values compared as
    # numbers.
    model_config = ConfigDict(frozen=True)

    value: DecimalString = Field(
        gt=0,
        max_digits=12,
        decimal_places=2,
        description="The size's value, such as `500`. Surrounding whitespace is"
        " trimmed, and it must then be more than 0, with at most 12 digits, 2 of"
        " them after the decimal point.",
        json_schema_extra={"pattern": SIZE_VALUE_PATTERN},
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


class ItemUpdateRequest(ItemCreateRequest):
    """An item, as a request to update one sends it."""

    model_config = ConfigDict(
        json_schema_extra=extend_descriptions(
            sizes="Sizes are sent without an `id`. One with the same value and unit"
            " as a size the item already has is that same size, so it keeps its"
            " `id`, and is unarchived if it was archived. An active size left out"
            " is deleted, or archived if a transaction uses it.",
            tag_ids="Tags the item already has that aren't listed are removed.",
        )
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


class ItemSizeList(ApiModel):
    """An item's sizes, as the API lists them, without paging."""

    data: list[ItemSizeResponse] = Field(
        description="The sizes, ordered by unit, in the order the unit list gives,"
        " then by value."
    )

    @classmethod
    def from_item_sizes(cls, sizes: Iterable[ItemSize]) -> Self:
        """Build the list of an item's stored sizes.

        Args:
            sizes: The sizes, in the order to list them.

        Returns:
            The sizes as the API lists them.
        """
        return cls(data=[ItemSizeResponse.from_item_size(size) for size in sizes])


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


class ItemListRow(ApiModel):
    """An item, as a row of the item list holds it.

    The sizes are left out; the item's own endpoint returns them.
    """

    id: UUID = Field(description="The item's id.")
    name: str = Field(description="The item's name.")
    archived_at: datetime | None = Field(
        description="When the item was archived, or null while it's active."
    )
    item_category: ItemCategoryReference = Field(
        description="A reference to the item's item category."
    )

    @classmethod
    def from_item(cls, listed: ItemWithCategory) -> Self:
        """Build the list row for an item with its item category.

        Args:
            listed: The item, with its item category.

        Returns:
            The item as a row of the list.
        """
        item = listed.item
        return cls(
            id=item.id,
            name=item.name,
            archived_at=item.archived_at,
            item_category=ItemCategoryReference.from_reference(listed.item_category),
        )


class ItemPage(Page[ItemListRow]):
    """One page of a list of items."""


class ItemParameters(ArchivableLookupResourceParameters[ItemSort]):
    """The query parameters of the item list."""

    item_category_id: UUID | None = Field(
        default=None,
        json_schema_extra=drop_null_branch,
        description="Lists only items in this item category. An id the current"
        " user has no item category with lists nothing.",
    )
    # Named for the list it holds here, and `tagId` on the wire, as each value
    # is sent as its own parameter.
    tag_ids: list[UUID] = Field(
        default=[],
        alias="tagId",
        description="Lists only items with any one of these tags. Repeat the"
        " parameter for each tag. An id the current user has no tag with"
        " matches no items.",
    )
    transaction_category_id: UUID | None = Field(
        default=None,
        json_schema_extra=drop_null_branch,
        description="Lists only items whose item category is linked to this"
        " transaction category, including links that don't apply while either"
        " category is archived. An id the current user has no transaction"
        " category with lists nothing.",
    )

    def criteria(self) -> ItemCriteria:
        """Build the criteria for the items the request asked for.

        Returns:
            The criteria, listing the items ``archived``, ``itemCategoryId``,
            ``tagId`` and ``transactionCategoryId`` choose.
        """
        return ItemCriteria(
            **asdict(super().criteria()),
            item_category_id=self.item_category_id,
            tag_ids=frozenset(self.tag_ids),
            transaction_category_id=self.transaction_category_id,
        )


class ItemSizeParameters(ApiModel):
    """The query parameters of an item's size list."""

    archived: ArchivedFilter = Field(
        default=ArchivedFilter.FALSE,
        description="Whether to list active sizes (`false`), archived sizes"
        " (`true`) or both (`all`).",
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


class ItemParentArchivedProblem(
    ProblemBase[Literal["/problems/parent-archived/item-category"]]
):
    """A `/problems/parent-archived/item-category` problem for an item."""

    item_category: ItemCategoryReference = Field(
        description="The item's item category, which is archived."
    )


class ItemNameConflictProblem(ProblemBase[Literal["/problems/name-conflict"]]):
    """A `/problems/name-conflict` problem for an item's name."""

    existing: ItemReference = Field(
        description="The item that already has the name, archived or not."
    )
    item_category: ItemCategoryReference = Field(
        description="The item category of the item that already has the name."
    )
