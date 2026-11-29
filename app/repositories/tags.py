"""SQL for the ``tags`` table."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Connection, Row, tstring

from app.repositories.sql_errors import translate_sql_constraint_errors


@dataclass(frozen=True)
class Tag:
    """A tag as stored.

    Attributes:
        id: The tag's id.
        name: The tag's name.
    """

    id: UUID
    name: str


class TagRepository(ABC):
    """Interface for storing tags.

    Every method is scoped to one user, whose tags are the only ones it sees.
    """

    @abstractmethod
    def create(self, user_id: UUID, name: str) -> Tag:
        """Create a tag.

        Args:
            user_id: The id of the user who owns the tag.
            name: The tag's name.

        Returns:
            The new tag.

        Raises:
            NameConflictError: If the user has another tag with the name.
        """

    @abstractmethod
    def get(self, user_id: UUID, tag_id: UUID) -> Tag | None:
        """Find one of a user's tags.

        Args:
            user_id: The id of the user who owns the tag.
            tag_id: The id of the tag to find.

        Returns:
            The tag, or ``None`` if the user has no tag with that id.
        """

    @abstractmethod
    def get_by_name(self, user_id: UUID, name: str) -> Tag | None:
        """Find the user's tag with a name, ignoring case.

        Args:
            user_id: The id of the user who owns the tag.
            name: The name to look for.

        Returns:
            The tag, or ``None`` if the user has no tag with that name.
        """


class SQLTagRepository(TagRepository):
    """SQL implementation of the tag repository."""

    def __init__(self, connection: Connection) -> None:
        """Create the repository.

        Args:
            connection: The connection every query runs on.
        """
        self._connection = connection

    def create(self, user_id: UUID, name: str) -> Tag:
        """Create a tag.

        Args:
            user_id: The id of the user who owns the tag.
            name: The tag's name.

        Returns:
            The new tag.

        Raises:
            NameConflictError: If the user has another tag with the name.
        """
        with translate_sql_constraint_errors(self._connection):
            row = self._connection.execute(
                tstring(t"""
                    INSERT INTO tags (user_id, name)
                    VALUES ({user_id}, {name})
                    RETURNING id, name
                """)
            ).one()
        return self._tag(row)

    def get(self, user_id: UUID, tag_id: UUID) -> Tag | None:
        """Find one of a user's tags.

        Args:
            user_id: The id of the user who owns the tag.
            tag_id: The id of the tag to find.

        Returns:
            The tag, or ``None`` if the user has no tag with that id.
        """
        row = self._connection.execute(
            tstring(t"""
                SELECT id, name
                FROM tags
                WHERE user_id = {user_id} AND id = {tag_id}
            """)
        ).first()
        return None if row is None else self._tag(row)

    def get_by_name(self, user_id: UUID, name: str) -> Tag | None:
        """Find the user's tag with a name, ignoring case.

        Args:
            user_id: The id of the user who owns the tag.
            name: The name to look for.

        Returns:
            The tag, or ``None`` if the user has no tag with that name.
        """
        row = self._connection.execute(
            tstring(t"""
                SELECT id, name
                FROM tags
                WHERE user_id = {user_id} AND lower(name) = lower({name})
            """)
        ).first()
        return None if row is None else self._tag(row)

    def _tag(self, row: Row[tuple[UUID, str]]) -> Tag:
        """Build a tag from a row of the ``tags`` table.

        Args:
            row: A row holding the tag's ``id`` and ``name``.

        Returns:
            The tag.
        """
        return Tag(id=row.id, name=row.name)
