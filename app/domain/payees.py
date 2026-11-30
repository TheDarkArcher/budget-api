"""A payee, as every layer sees it."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


@dataclass(frozen=True)
class Payee:
    """A payee as stored.

    Attributes:
        id: The payee's id.
        name: The payee's name.
        archived_at: When the payee was archived, or ``None`` while it's active.
    """

    id: UUID
    name: str
    archived_at: datetime | None
