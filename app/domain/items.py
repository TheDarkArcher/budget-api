"""An item and its sizes, as every layer sees them."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from app.domain.references import Reference
from app.domain.tags import Tag


class SizeUnit(StrEnum):
    """The unit of an item's size, in the order sizes are sorted by."""

    G = "g"
    KG = "kg"
    ML = "mL"
    L = "L"
    EACH = "each"
    UNIT = "unit"
    PACK = "pack"


@dataclass(frozen=True)
class Size:
    """A size's value and unit, which identify it among its item's sizes.

    Values are compared as numbers, so ``Decimal("500")`` and
    ``Decimal("500.00")`` are the same size.

    Attributes:
        value: The size's value, such as 500.
        unit: The size's unit, such as grams.
    """

    value: Decimal
    unit: SizeUnit


@dataclass(frozen=True)
class ItemSize:
    """One of an item's sizes as stored.

    Attributes:
        id: The size's id.
        value: The size's value, such as 500.
        unit: The size's unit, such as grams.
        archived_at: When the size was archived, or ``None`` while it's active.
    """

    id: UUID
    value: Decimal
    unit: SizeUnit
    archived_at: datetime | None


@dataclass(frozen=True)
class Item:
    """An item as stored.

    Attributes:
        id: The item's id.
        name: The item's name.
        item_category_id: The id of the item's item category.
        archived_at: When the item was archived, or ``None`` while it's active.
    """

    id: UUID
    name: str
    item_category_id: UUID
    archived_at: datetime | None


@dataclass(frozen=True)
class ItemWithDetails:
    """An item with its item category, its current sizes and its tags.

    Attributes:
        item: The item.
        item_category: A reference to the item's item category.
        sizes: The item's active sizes, or for an archived item the sizes
            archived with it, ordered by unit, then value.
        tags: The item's tags, ordered by name ignoring case, then id.
    """

    item: Item
    item_category: Reference
    sizes: tuple[ItemSize, ...]
    tags: tuple[Tag, ...]
