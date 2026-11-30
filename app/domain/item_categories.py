"""An item category, as every layer sees it."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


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
