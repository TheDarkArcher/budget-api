"""SQL for the ``items`` table, and each item's ``item_sizes`` and ``item_tags``."""

from abc import ABC, abstractmethod
from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from sqlalchemy import Connection, Row, tstring

from app.domain.items import Item, ItemSize, Size, SizeUnit
from app.domain.tags import Tag
from app.repositories.sql_errors import translate_sql_constraint_errors


class ItemRepository(ABC):
    """Interface for storing items, their sizes and their links to tags.

    Every method that takes a user id is scoped to that user, whose items are
    the only ones it sees.
    """

    @abstractmethod
    def create(self, user_id: UUID, name: str, item_category_id: UUID) -> Item:
        """Create an active item, with no sizes.

        Args:
            user_id: The id of the user who owns the item.
            name: The item's name.
            item_category_id: The id of the item's item category, one of the
                user's.

        Returns:
            The new item.

        Raises:
            NameConflictError: If the user has another item with the name.
        """

    @abstractmethod
    def get(self, user_id: UUID, item_id: UUID) -> Item | None:
        """Find one of a user's items, archived or not.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item to find.

        Returns:
            The item, or ``None`` if the user has no item with that id.
        """

    @abstractmethod
    def get_by_name(self, user_id: UUID, name: str) -> Item | None:
        """Find the user's item with a name, ignoring case.

        Archived items are included.

        Args:
            user_id: The id of the user who owns the item.
            name: The name to look for.

        Returns:
            The item, or ``None`` if the user has no item with that name.
        """

    @abstractmethod
    def set_sizes(self, user_id: UUID, item_id: UUID, sizes: Iterable[Size]) -> None:
        """Set the active sizes of one of a user's items.

        The given sizes are added as active sizes. Does nothing if the user has
        no item with that id.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item.
            sizes: The item's sizes, none of which the item has yet.
        """

    @abstractmethod
    def set_tags(self, user_id: UUID, item_id: UUID, tag_ids: Iterable[UUID]) -> None:
        """Give one of a user's items tags.

        The given tags are added to the item's tags. Does nothing if the user
        has no item with that id.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item.
            tag_ids: The ids of the user's tags to add, none of which the item
                has yet.
        """

    @abstractmethod
    def current_sizes(self, user_id: UUID, item_id: UUID) -> tuple[ItemSize, ...]:
        """Find the sizes of one of a user's items that apply to it.

        Those are an active item's active sizes, or an archived item's sizes
        archived with it.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item.

        Returns:
            The sizes, ordered by unit, in the unit list's order, then value.
            Empty if the user has no item with that id.
        """

    @abstractmethod
    def linked_tags(self, user_id: UUID, item_id: UUID) -> tuple[Tag, ...]:
        """Find the tags of one of a user's items.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item.

        Returns:
            The tags, ordered by name ignoring case, then id. Empty if the item
            has none, or the user has no item with that id.
        """

    @abstractmethod
    def archive_in_category(
        self, user_id: UUID, item_category_id: UUID, archived_at: datetime
    ) -> None:
        """Archive a user's active items in an item category, with their active sizes.

        Items and sizes already archived keep their archive time.

        Args:
            user_id: The id of the user who owns the items.
            item_category_id: The id of the items' item category.
            archived_at: The time to archive them at.
        """

    @abstractmethod
    def unarchive_in_category(
        self, user_id: UUID, item_category_id: UUID, archived_at: datetime
    ) -> None:
        """Unarchive a user's items archived at a given time in an item category.

        Only the items archived at the given time are unarchived, along with any
        of their sizes archived at the same time.

        Args:
            user_id: The id of the user who owns the items.
            item_category_id: The id of the items' item category.
            archived_at: The time the items and sizes were archived at.
        """


class SQLItemRepository(ItemRepository):
    """SQL implementation of the item repository."""

    def __init__(self, connection: Connection) -> None:
        """Create the repository.

        Args:
            connection: The connection every query runs on.
        """
        self._connection = connection

    def create(self, user_id: UUID, name: str, item_category_id: UUID) -> Item:
        """Create an active item, with no sizes.

        Args:
            user_id: The id of the user who owns the item.
            name: The item's name.
            item_category_id: The id of the item's item category, one of the
                user's.

        Returns:
            The new item.

        Raises:
            NameConflictError: If the user has another item with the name.
        """
        with translate_sql_constraint_errors(self._connection):
            row = self._connection.execute(
                tstring(t"""
                    INSERT INTO items (user_id, name, item_category_id)
                    VALUES ({user_id}, {name}, {item_category_id})
                    RETURNING id, name, item_category_id, archived_at
                """)
            ).one()
        return self._item(row)

    def get(self, user_id: UUID, item_id: UUID) -> Item | None:
        """Find one of a user's items, archived or not.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item to find.

        Returns:
            The item, or ``None`` if the user has no item with that id.
        """
        row = self._connection.execute(
            tstring(t"""
                SELECT id, name, item_category_id, archived_at
                FROM items
                WHERE user_id = {user_id} AND id = {item_id}
            """)
        ).first()
        return None if row is None else self._item(row)

    def get_by_name(self, user_id: UUID, name: str) -> Item | None:
        """Find the user's item with a name, ignoring case.

        Archived items are included.

        Args:
            user_id: The id of the user who owns the item.
            name: The name to look for.

        Returns:
            The item, or ``None`` if the user has no item with that name.
        """
        row = self._connection.execute(
            tstring(t"""
                SELECT id, name, item_category_id, archived_at
                FROM items
                WHERE user_id = {user_id} AND lower(name) = lower({name})
            """)
        ).first()
        return None if row is None else self._item(row)

    def set_sizes(self, user_id: UUID, item_id: UUID, sizes: Iterable[Size]) -> None:
        """Set the active sizes of one of a user's items.

        The given sizes are added as active sizes. Does nothing if the user has
        no item with that id. Sizes have no owner of their own, so the item is
        checked to be the user's before its sizes are changed; an item's owner
        never changes, so the check holds for every statement after it.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item.
            sizes: The item's sizes, none of which the item has yet.
        """
        if self.get(user_id, item_id) is None:
            return
        new_sizes = list(sizes)
        values = [size.value for size in new_sizes]
        units = [size.unit for size in new_sizes]
        self._connection.execute(
            tstring(t"""
                INSERT INTO item_sizes (item_id, size_value, size_unit)
                SELECT {item_id}, size_value, size_unit
                FROM unnest(CAST({values} AS numeric[]), CAST({units} AS size_unit[]))
                    AS new_sizes (size_value, size_unit)
            """)
        )

    def set_tags(self, user_id: UUID, item_id: UUID, tag_ids: Iterable[UUID]) -> None:
        """Give one of a user's items tags.

        The given tags are added to the item's tags. Does nothing if the user
        has no item with that id. Tag links have no owner of their own, so the
        item is checked to be the user's before its tags are changed; an item's
        owner never changes, so the check holds for every statement after it.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item.
            tag_ids: The ids of the user's tags to add, none of which the item
                has yet.
        """
        if self.get(user_id, item_id) is None:
            return
        ids = list(tag_ids)
        self._connection.execute(
            tstring(t"""
                INSERT INTO item_tags (item_id, tag_id)
                SELECT {item_id}, tag_id
                FROM unnest(CAST({ids} AS uuid[])) AS new_tags (tag_id)
            """)
        )

    def current_sizes(self, user_id: UUID, item_id: UUID) -> tuple[ItemSize, ...]:
        """Find the sizes of one of a user's items that apply to it.

        Those are an active item's active sizes, or an archived item's sizes
        archived with it. Sizes have no owner of their own, so they're scoped
        to the user through their item.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item.

        Returns:
            The sizes, ordered by unit, in the unit list's order, then value.
            Empty if the user has no item with that id.
        """
        rows = self._connection.execute(
            tstring(t"""
                SELECT
                    item_sizes.id,
                    item_sizes.size_value,
                    item_sizes.size_unit,
                    item_sizes.archived_at
                FROM item_sizes
                    JOIN items ON item_sizes.item_id = items.id
                WHERE items.user_id = {user_id}
                    AND items.id = {item_id}
                    AND item_sizes.archived_at IS NOT DISTINCT FROM items.archived_at
                ORDER BY item_sizes.size_unit, item_sizes.size_value
            """)
        )
        return tuple(
            ItemSize(
                id=row.id,
                value=row.size_value,
                unit=SizeUnit(row.size_unit),
                archived_at=row.archived_at,
            )
            for row in rows
        )

    def linked_tags(self, user_id: UUID, item_id: UUID) -> tuple[Tag, ...]:
        """Find the tags of one of a user's items.

        Tag links have no owner of their own, so they're scoped to the user
        through their item.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item.

        Returns:
            The tags, ordered by name ignoring case, then id. Empty if the item
            has none, or the user has no item with that id.
        """
        rows = self._connection.execute(
            tstring(t"""
                SELECT tags.id, tags.name
                FROM item_tags
                    JOIN items ON item_tags.item_id = items.id
                    JOIN tags ON item_tags.tag_id = tags.id
                WHERE items.user_id = {user_id} AND items.id = {item_id}
                ORDER BY lower(tags.name), tags.id
            """)
        )
        return tuple(Tag(id=row.id, name=row.name) for row in rows)

    def archive_in_category(
        self, user_id: UUID, item_category_id: UUID, archived_at: datetime
    ) -> None:
        """Archive a user's active items in an item category, with their active sizes.

        Items and sizes already archived keep their archive time. Sizes have
        no owner of their own, so they're scoped to the user through their
        item.

        Args:
            user_id: The id of the user who owns the items.
            item_category_id: The id of the items' item category.
            archived_at: The time to archive them at.
        """
        self._connection.execute(
            tstring(t"""
                UPDATE item_sizes
                SET archived_at = {archived_at}
                FROM items
                WHERE item_sizes.item_id = items.id
                    AND items.user_id = {user_id}
                    AND items.item_category_id = {item_category_id}
                    AND items.archived_at IS NULL
                    AND item_sizes.archived_at IS NULL
            """)
        )
        self._connection.execute(
            tstring(t"""
                UPDATE items
                SET archived_at = {archived_at}
                WHERE user_id = {user_id}
                    AND item_category_id = {item_category_id}
                    AND archived_at IS NULL
            """)
        )

    def unarchive_in_category(
        self, user_id: UUID, item_category_id: UUID, archived_at: datetime
    ) -> None:
        """Unarchive a user's items archived at a given time in an item category.

        Only the items archived at the given time are unarchived, along with any
        of their sizes archived at the same time. Sizes have no owner of their
        own, so they're scoped to the user through their item.

        Args:
            user_id: The id of the user who owns the items.
            item_category_id: The id of the items' item category.
            archived_at: The time the items and sizes were archived at.
        """
        self._connection.execute(
            tstring(t"""
                UPDATE item_sizes
                SET archived_at = NULL
                FROM items
                WHERE item_sizes.item_id = items.id
                    AND items.user_id = {user_id}
                    AND items.item_category_id = {item_category_id}
                    AND items.archived_at = {archived_at}
                    AND item_sizes.archived_at = {archived_at}
            """)
        )
        self._connection.execute(
            tstring(t"""
                UPDATE items
                SET archived_at = NULL
                WHERE user_id = {user_id}
                    AND item_category_id = {item_category_id}
                    AND archived_at = {archived_at}
            """)
        )

    def _item(self, row: Row[tuple[UUID, str, UUID, datetime | None]]) -> Item:
        """Build an item from a row of the ``items`` table.

        Args:
            row: A row holding the item's ``id``, ``name``, ``item_category_id``
                and ``archived_at``.

        Returns:
            The item.
        """
        return Item(
            id=row.id,
            name=row.name,
            item_category_id=row.item_category_id,
            archived_at=row.archived_at,
        )
