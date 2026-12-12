"""Domain errors: rules a request broke, raised below the API and reported by it."""

from enum import StrEnum
from uuid import UUID


class DomainError(Exception):
    """A request broke a domain rule, so it can't be carried out."""


class NotFoundError(DomainError):
    """The user has no record with the id a request named."""


class NameConflictError(DomainError):
    """A name is already used by another of the user's records, archived or not."""


class Blocker(StrEnum):
    """What keeps a record in use, so it can't be deleted."""

    TRANSACTION = "transaction"
    ITEM = "item"
    ITEM_CATEGORY = "item-category"


class InUseError(DomainError):
    """A record can't be deleted because something still uses it."""

    def __init__(self, blocked_by: Blocker) -> None:
        """Name what keeps the record in use.

        Args:
            blocked_by: What uses the record.
        """
        super().__init__(f"in use by {blocked_by}")
        self.blocked_by = blocked_by


class ArchivedError(DomainError):
    """An archived record, or a link to an archived category, can't be changed."""


class ParentArchivedError(DomainError):
    """A record can't be unarchived while the record it belongs to is archived."""


class TypeChangeError(DomainError):
    """A transaction category's type can't be changed after it's created."""


class InvalidReferenceError(DomainError):
    """A request refers to records that are unknown, another user's or archived."""

    def __init__(self, ids: frozenset[UUID]) -> None:
        """Name the ids that can't be used.

        Args:
            ids: Every id in the request that names no active record of the user's.
        """
        super().__init__(f"invalid references: {', '.join(sorted(map(str, ids)))}")
        self.ids = ids


class NoLinkedCategoryError(DomainError):
    """An item category must be linked to at least one transaction category."""


class NoSizeError(DomainError):
    """An item must have at least one size."""
