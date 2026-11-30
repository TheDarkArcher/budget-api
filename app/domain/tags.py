"""A tag, as every layer sees it."""

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class Tag:
    """A tag as stored.

    Attributes:
        id: The tag's id.
        name: The tag's name.
    """

    id: UUID
    name: str
