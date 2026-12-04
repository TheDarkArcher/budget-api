"""SQL for the ``items`` table and the ``item_sizes`` of each item."""

from abc import ABC, abstractmethod
from datetime import datetime
from uuid import UUID

from sqlalchemy import Connection, tstring


class ItemRepository(ABC):
    """Interface for storing items and their sizes.

    Every method that takes a user id is scoped to that user, whose items are
    the only ones it sees.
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
