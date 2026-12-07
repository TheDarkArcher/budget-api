"""SQL for the ``tags`` table."""

from abc import ABC, abstractmethod
from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import Connection, Row, tstring

from app.domain.lists import LookupResourceCriteria, NameSort, RecordPage
from app.domain.tags import Tag
from app.repositories.sql_errors import translate_sql_constraint_errors
from app.repositories.sql_lists import SQL_NAME_SORTS, SQLLookupResourceLists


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
    def invalid_ids(self, user_id: UUID, tag_ids: Iterable[UUID]) -> frozenset[UUID]:
        """Find which ids aren't ids of a user's tags.

        Args:
            user_id: The id of the user who must own the tags.
            tag_ids: The ids to check.

        Returns:
            The ids that are unknown or for another user's tag.
        """

    @abstractmethod
    def update(self, user_id: UUID, tag_id: UUID, name: str) -> Tag | None:
        """Rename one of a user's tags.

        Args:
            user_id: The id of the user who owns the tag.
            tag_id: The id of the tag to rename.
            name: The tag's new name.

        Returns:
            The renamed tag, or ``None`` if the user has no tag with that id.

        Raises:
            NameConflictError: If the user has another tag with the name.
        """

    @abstractmethod
    def delete(self, user_id: UUID, tag_id: UUID) -> bool:
        """Delete one of a user's tags, removing it from its items.

        Args:
            user_id: The id of the user who owns the tag.
            tag_id: The id of the tag to delete.

        Returns:
            Whether the tag was deleted, which it isn't if the user has no
            tag with that id.
        """

    @abstractmethod
    def list(
        self, user_id: UUID, criteria: LookupResourceCriteria[NameSort]
    ) -> RecordPage[Tag]:
        """List one page of a user's tags.

        Args:
            user_id: The id of the user who owns the tags.
            criteria: Which of the tags to list, and which page of them.

        Returns:
            The tags on the page, and how many match in all.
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

    def invalid_ids(self, user_id: UUID, tag_ids: Iterable[UUID]) -> frozenset[UUID]:
        """Find which ids aren't ids of a user's tags.

        Args:
            user_id: The id of the user who must own the tags.
            tag_ids: The ids to check.

        Returns:
            The ids that are unknown or for another user's tag.
        """
        ids = list(tag_ids)
        invalid = self._connection.execute(
            tstring(t"""
                SELECT requested_id
                FROM unnest(CAST({ids} AS uuid[])) AS requested_id
                WHERE NOT EXISTS (
                    SELECT FROM tags
                    WHERE tags.id = requested_id AND tags.user_id = {user_id}
                )
            """)
        ).scalars()
        return frozenset(invalid)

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

    def update(self, user_id: UUID, tag_id: UUID, name: str) -> Tag | None:
        """Rename one of a user's tags.

        Args:
            user_id: The id of the user who owns the tag.
            tag_id: The id of the tag to rename.
            name: The tag's new name.

        Returns:
            The renamed tag, or ``None`` if the user has no tag with that id.

        Raises:
            NameConflictError: If the user has another tag with the name.
        """
        with translate_sql_constraint_errors(self._connection):
            row = self._connection.execute(
                tstring(t"""
                    UPDATE tags
                    SET name = {name}
                    WHERE user_id = {user_id} AND id = {tag_id}
                    RETURNING id, name
                """)
            ).first()
        return None if row is None else self._tag(row)

    def delete(self, user_id: UUID, tag_id: UUID) -> bool:
        """Delete one of a user's tags, removing it from its items.

        Args:
            user_id: The id of the user who owns the tag.
            tag_id: The id of the tag to delete.

        Returns:
            Whether the tag was deleted, which it isn't if the user has no
            tag with that id.
        """
        row = self._connection.execute(
            tstring(t"""
                DELETE FROM tags
                WHERE user_id = {user_id} AND id = {tag_id}
                RETURNING id
            """)
        ).first()
        return row is not None

    def list(
        self, user_id: UUID, criteria: LookupResourceCriteria[NameSort]
    ) -> RecordPage[Tag]:
        """List one page of a user's tags.

        Args:
            user_id: The id of the user who owns the tags.
            criteria: Which of the tags to list, and which page of them.

        Returns:
            The tags on the page, and how many match in all.
        """
        # Tags are never archived, but the shared lists filter on archived_at.
        tags = tstring(t"""
            SELECT id, name, NULL AS archived_at
            FROM tags
            WHERE user_id = {user_id}
        """)
        page = SQLLookupResourceLists(self._connection, SQL_NAME_SORTS).fetch_page(
            tags, criteria
        )
        return RecordPage([self._tag(row) for row in page.records], page.total_items)

    def _tag(self, row: Row[tuple[UUID, str]]) -> Tag:
        """Build a tag from a row of the ``tags`` table.

        Args:
            row: A row holding the tag's ``id`` and ``name``.

        Returns:
            The tag.
        """
        return Tag(id=row.id, name=row.name)
