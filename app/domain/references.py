"""A reference to a related record, as every layer sees it."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True)
class Reference:
    """A related record, identified by its id and name.

    Anything else about the record is read from the record itself.

    Attributes:
        id: The record's id.
        name: The record's name.
        archived_at: When the record was archived, or ``None`` while it's
            active.
    """

    id: UUID
    name: str
    archived_at: datetime | None
