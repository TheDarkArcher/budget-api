"""An item category, as every layer sees it."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.domain.references import Reference


@dataclass(frozen=True)
class ItemCategory:
    """An item category as stored.

    Attributes:
        id: The category's id.
        name: The category's name.
        archived_at: When the category was archived, or ``None`` while it's
            active.
    """

    id: UUID
    name: str
    archived_at: datetime | None


@dataclass(frozen=True)
class ItemCategoryWithLinks:
    """An item category with the transaction categories its links apply to.

    Attributes:
        category: The item category.
        transaction_categories: References to the active transaction categories
            it's linked to, leaving out links an update removed, ordered by name
            ignoring case, then id. Listed whether or not the item category is
            archived.
    """

    category: ItemCategory
    transaction_categories: tuple[Reference, ...]
