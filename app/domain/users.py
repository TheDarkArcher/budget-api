"""A user, as every layer sees it."""

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class User:
    """A user as stored in the database."""

    id: UUID
    name: str
