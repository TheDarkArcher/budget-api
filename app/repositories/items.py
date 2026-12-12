"""SQL for the ``items`` table, and each item's ``item_sizes`` and ``item_tags``."""

from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import Connection, Row, TextClause, text, tstring

from app.core.errors import InvalidReferenceError
from app.domain.items import (
    Item,
    ItemCriteria,
    ItemSize,
    ItemSort,
    ItemWithCategory,
    Size,
    SizeUnit,
)
from app.domain.lists import ArchivedFilter, RecordPage, SortOrder
from app.domain.references import Reference
from app.domain.tags import Tag
from app.repositories.sql_errors import translate_sql_constraint_errors
from app.repositories.sql_lists import SQL_NAME_ORDER, SQLLookupResourceLists

# The item list's sorts. Sorting by item category sorts by the category's name,
# then the item's.
SQL_ITEM_SORTS: Mapping[ItemSort, Mapping[SortOrder, TextClause]] = {
    ItemSort.NAME: SQL_NAME_ORDER,
    ItemSort.ITEM_CATEGORY: {
        SortOrder.ASC: text("lower(item_category_name), lower(name), id"),
        SortOrder.DESC: text(
            "lower(item_category_name) DESC, lower(name) DESC, id DESC"
        ),
    },
}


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
            item_category_id: The id of the item's item category.

        Returns:
            The new item.

        Raises:
            InvalidReferenceError: If the item category isn't one of the user's
                active item categories.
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
    def update(
        self, user_id: UUID, item_id: UUID, name: str, item_category_id: UUID
    ) -> Item | None:
        """Change the name and item category of one of a user's items.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item to change.
            name: The item's new name.
            item_category_id: The id of the item's new item category.

        Returns:
            The changed item, or ``None`` if the user has no item with that id.

        Raises:
            InvalidReferenceError: If the item category isn't one of the user's
                active item categories.
            NameConflictError: If the user has another item with the name.
            ArchivedError: If the item is archived.
        """

    @abstractmethod
    def set_sizes(self, user_id: UUID, item_id: UUID, sizes: Iterable[Size]) -> None:
        """Set the active sizes of one of a user's items.

        Active sizes that aren't given are deleted, or archived if a transaction
        line uses them, and the given ones are added, or unarchived if the item
        has them archived. Sizes are matched by value and unit, and one the item
        already has keeps its id. Other archived sizes are left as they are. Does
        nothing if the user has no item with that id.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item.
            sizes: The item's sizes, each once.
        """

    @abstractmethod
    def set_tags(self, user_id: UUID, item_id: UUID, tag_ids: Iterable[UUID]) -> None:
        """Set the tags of one of a user's items.

        Tags that aren't given are removed from the item, and the given ones it
        doesn't have yet are added. Does nothing if the user has no item with
        that id.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item.
            tag_ids: The ids of the item's tags, each one of the user's.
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
    def list_sizes(
        self, user_id: UUID, item_id: UUID, archived: ArchivedFilter
    ) -> tuple[ItemSize, ...]:
        """List the sizes of one of a user's items, active, archived or both.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item.
            archived: Whether to list active sizes, archived sizes or both.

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
    def list(
        self, user_id: UUID, criteria: ItemCriteria
    ) -> RecordPage[ItemWithCategory]:
        """List one page of a user's items, each with its item category.

        Args:
            user_id: The id of the user who owns the items.
            criteria: Which of the items to list, and which page of them.

        Returns:
            The items on the page, and how many match in all.
        """

    @abstractmethod
    def archive(self, user_id: UUID, item_id: UUID) -> tuple[Item, datetime] | None:
        """Archive one of a user's active items, leaving its sizes as they are.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item to archive.

        Returns:
            The archived item and the time it was archived at, or ``None`` if the
            user has no active item with that id.
        """

    @abstractmethod
    def unarchive(self, user_id: UUID, item_id: UUID) -> tuple[Item, datetime] | None:
        """Unarchive one of a user's archived items, leaving its sizes as they are.

        The item is unarchived only while its item category is active.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item to unarchive.

        Returns:
            The active item and the time it had been archived at, or ``None`` if
            the user has no archived item with that id or its item category is
            archived.
        """

    @abstractmethod
    def archive_sizes(
        self, user_id: UUID, item_id: UUID, archived_at: datetime
    ) -> None:
        """Archive the active sizes of one of a user's items.

        Sizes already archived keep their archive time.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item.
            archived_at: The time to archive the sizes at.
        """

    @abstractmethod
    def unarchive_sizes(
        self, user_id: UUID, item_id: UUID, archived_at: datetime
    ) -> None:
        """Unarchive the sizes of one of a user's items archived at a given time.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item.
            archived_at: The time the sizes were archived at.
        """

    @abstractmethod
    def delete(self, user_id: UUID, item_id: UUID) -> bool:
        """Delete one of a user's items, archived or not, with its sizes and tags.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item to delete.

        Returns:
            Whether the item was deleted, which it isn't if the user has no item
            with that id.

        Raises:
            InUseError: If a transaction line uses one of the item's sizes.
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
            item_category_id: The id of the item's item category.

        Returns:
            The new item.

        Raises:
            InvalidReferenceError: If the item category isn't one of the user's
                active item categories.
            NameConflictError: If the user has another item with the name.
        """
        self._lock_active_item_category(user_id, item_category_id)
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

    def update(
        self, user_id: UUID, item_id: UUID, name: str, item_category_id: UUID
    ) -> Item | None:
        """Change the name and item category of one of a user's items.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item to change.
            name: The item's new name.
            item_category_id: The id of the item's new item category.

        Returns:
            The changed item, or ``None`` if the user has no item with that id.

        Raises:
            InvalidReferenceError: If the item category isn't one of the user's
                active item categories.
            NameConflictError: If the user has another item with the name.
            ArchivedError: If the item is archived.
        """
        self._lock_active_item_category(user_id, item_category_id)
        with translate_sql_constraint_errors(self._connection):
            row = self._connection.execute(
                tstring(t"""
                    UPDATE items
                    SET name = {name}, item_category_id = {item_category_id}
                    WHERE user_id = {user_id} AND id = {item_id}
                    RETURNING id, name, item_category_id, archived_at
                """)
            ).first()
        return None if row is None else self._item(row)

    def set_sizes(self, user_id: UUID, item_id: UUID, sizes: Iterable[Size]) -> None:
        """Set the active sizes of one of a user's items.

        Active sizes that aren't given are deleted, or archived if a transaction
        line uses them, and the given ones are added, or unarchived if the item
        has them archived. Sizes are matched by value and unit, and one the item
        already has keeps its id. Other archived sizes are left as they are. Does
        nothing if the user has no item with that id. Sizes have no owner of
        their own, so the item is checked to be the user's before its sizes are
        changed; an item's owner never changes, so the check holds for every
        statement after it.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item.
            sizes: The item's sizes, each once.
        """
        if self.get(user_id, item_id) is None:
            return
        given_sizes = list(sizes)
        values = [size.value for size in given_sizes]
        units = [size.unit for size in given_sizes]
        # Locking the removed sizes makes a transaction line being added with one
        # finish first, so the statements after this see every line that uses them.
        removed_ids = list(
            self._connection.execute(
                tstring(t"""
                    SELECT id
                    FROM item_sizes
                    WHERE item_id = {item_id}
                        AND archived_at IS NULL
                        AND (size_value, size_unit) NOT IN (
                            SELECT size_value, size_unit
                            FROM unnest(
                                CAST({values} AS numeric[]),
                                CAST({units} AS size_unit[])
                            ) AS given_sizes (size_value, size_unit)
                        )
                    FOR UPDATE
                """)
            ).scalars()
        )
        self._connection.execute(
            tstring(t"""
                UPDATE item_sizes
                SET archived_at = now()
                WHERE id = ANY(CAST({removed_ids} AS uuid[]))
                    AND EXISTS (
                        SELECT FROM transaction_lines
                        WHERE transaction_lines.item_size_id = item_sizes.id
                    )
            """)
        )
        # The removed sizes still active are the ones no line uses.
        self._connection.execute(
            tstring(t"""
                DELETE FROM item_sizes
                WHERE id = ANY(CAST({removed_ids} AS uuid[]))
                    AND archived_at IS NULL
            """)
        )
        self._connection.execute(
            tstring(t"""
                INSERT INTO item_sizes (item_id, size_value, size_unit)
                SELECT {item_id}, size_value, size_unit
                FROM unnest(CAST({values} AS numeric[]), CAST({units} AS size_unit[]))
                    AS given_sizes (size_value, size_unit)
                ON CONFLICT (item_id, size_value, size_unit)
                DO UPDATE SET archived_at = NULL
                WHERE item_sizes.archived_at IS NOT NULL
            """)
        )

    def set_tags(self, user_id: UUID, item_id: UUID, tag_ids: Iterable[UUID]) -> None:
        """Set the tags of one of a user's items.

        Tags that aren't given are removed from the item, and the given ones it
        doesn't have yet are added. Does nothing if the user has no item with
        that id. Tag links have no owner of their own, so the item is checked to
        be the user's before its tags are changed; an item's owner never changes,
        so the check holds for every statement after it.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item.
            tag_ids: The ids of the item's tags, each one of the user's.
        """
        if self.get(user_id, item_id) is None:
            return
        ids = list(tag_ids)
        self._connection.execute(
            tstring(t"""
                DELETE FROM item_tags
                WHERE item_id = {item_id}
                    AND tag_id != ALL (CAST({ids} AS uuid[]))
            """)
        )
        self._connection.execute(
            tstring(t"""
                INSERT INTO item_tags (item_id, tag_id)
                SELECT {item_id}, tag_id
                FROM unnest(CAST({ids} AS uuid[])) AS given_tags (tag_id)
                ON CONFLICT (item_id, tag_id) DO NOTHING
            """)
        )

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
        return self._select_sizes(user_id, item_id, "current")

    def list_sizes(
        self, user_id: UUID, item_id: UUID, archived: ArchivedFilter
    ) -> tuple[ItemSize, ...]:
        """List the sizes of one of a user's items, active, archived or both.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item.
            archived: Whether to list active sizes, archived sizes or both.

        Returns:
            The sizes, ordered by unit, in the unit list's order, then value.
            Empty if the user has no item with that id.
        """
        return self._select_sizes(user_id, item_id, archived)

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

    def list(
        self, user_id: UUID, criteria: ItemCriteria
    ) -> RecordPage[ItemWithCategory]:
        """List one page of a user's items, each with its item category.

        The transaction category filter matches through links an update
        hasn't removed, whether or not either category is archived. The links
        to tags and categories have no owner of their own, so they're scoped to
        the user through the item and its item category.

        Args:
            user_id: The id of the user who owns the items.
            criteria: Which of the items to list, and which page of them.

        Returns:
            The items on the page, and how many match in all.
        """
        item_category_filter = (
            tstring(t"")
            if criteria.item_category_id is None
            else tstring(t"AND items.item_category_id = {criteria.item_category_id}")
        )
        tag_ids = list(criteria.tag_ids)
        tag_filter = (
            tstring(t"")
            if not tag_ids
            else tstring(t"""
                AND EXISTS (
                    SELECT FROM item_tags
                    WHERE item_tags.item_id = items.id
                        AND item_tags.tag_id = ANY(CAST({tag_ids} AS uuid[]))
                )
            """)
        )
        transaction_category_filter = (
            tstring(t"")
            if criteria.transaction_category_id is None
            else tstring(t"""
                AND EXISTS (
                    SELECT FROM transaction_category_item_categories
                    WHERE transaction_category_item_categories.item_category_id
                            = item_categories.id
                        AND transaction_category_item_categories.transaction_category_id
                            = {criteria.transaction_category_id}
                        AND transaction_category_item_categories.archived_at IS NULL
                )
            """)
        )
        items = tstring(t"""
            SELECT
                items.id,
                items.name,
                items.item_category_id,
                items.archived_at,
                item_categories.name AS item_category_name,
                item_categories.archived_at AS item_category_archived_at
            FROM items
                JOIN item_categories ON items.item_category_id = item_categories.id
            WHERE items.user_id = {user_id}
                AND item_categories.user_id = {user_id}
                {item_category_filter}
                {tag_filter}
                {transaction_category_filter}
        """)
        page = SQLLookupResourceLists(self._connection, SQL_ITEM_SORTS).fetch_page(
            items, criteria
        )
        return RecordPage(
            [self._item_with_category(row) for row in page.records], page.total_items
        )

    def archive(self, user_id: UUID, item_id: UUID) -> tuple[Item, datetime] | None:
        """Archive one of a user's active items, leaving its sizes as they are.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item to archive.

        Returns:
            The archived item and the time it was archived at, or ``None`` if the
            user has no active item with that id.
        """
        # Locking the item category before the item, in the same order as an
        # archive of the item category, means the two can't deadlock: whichever
        # locks the item category second waits for the other to finish.
        self._lock_item_category_of_item(user_id, item_id)
        row = self._connection.execute(
            tstring(t"""
                UPDATE items
                SET archived_at = now()
                WHERE user_id = {user_id}
                    AND id = {item_id}
                    AND archived_at IS NULL
                RETURNING id, name, item_category_id, archived_at
            """)
        ).first()
        return None if row is None else (self._item(row), row.archived_at)

    def unarchive(self, user_id: UUID, item_id: UUID) -> tuple[Item, datetime] | None:
        """Unarchive one of a user's archived items, leaving its sizes as they are.

        The item is unarchived only while its item category is active.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item to unarchive.

        Returns:
            The active item and the time it had been archived at, or ``None`` if
            the user has no archived item with that id or its item category is
            archived.
        """
        # Locking the item category before it's checked means an archive of the
        # item category that is in progress is waited for and seen, rather than
        # missed.
        self._lock_item_category_of_item(user_id, item_id)
        # Locking the item as it's found means that of two concurrent
        # unarchives, only one finds it archived and returns its archive time.
        row = self._connection.execute(
            tstring(t"""
                WITH archived_item AS (
                    SELECT items.id, items.archived_at
                    FROM items
                        JOIN item_categories
                            ON items.item_category_id = item_categories.id
                    WHERE items.user_id = {user_id}
                        AND items.id = {item_id}
                        AND items.archived_at IS NOT NULL
                        AND item_categories.archived_at IS NULL
                    FOR UPDATE OF items
                )
                UPDATE items
                SET archived_at = NULL
                FROM archived_item
                WHERE items.id = archived_item.id
                RETURNING
                    items.id,
                    items.name,
                    items.item_category_id,
                    items.archived_at,
                    archived_item.archived_at AS previous_archived_at
            """)
        ).first()
        if row is None:
            return None
        return self._item(row), row.previous_archived_at

    def archive_sizes(
        self, user_id: UUID, item_id: UUID, archived_at: datetime
    ) -> None:
        """Archive the active sizes of one of a user's items.

        Sizes already archived keep their archive time. Sizes have no owner of
        their own, so they're scoped to the user through their item.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item.
            archived_at: The time to archive the sizes at.
        """
        self._connection.execute(
            tstring(t"""
                UPDATE item_sizes
                SET archived_at = {archived_at}
                FROM items
                WHERE item_sizes.item_id = items.id
                    AND items.user_id = {user_id}
                    AND items.id = {item_id}
                    AND item_sizes.archived_at IS NULL
            """)
        )

    def unarchive_sizes(
        self, user_id: UUID, item_id: UUID, archived_at: datetime
    ) -> None:
        """Unarchive the sizes of one of a user's items archived at a given time.

        Sizes have no owner of their own, so they're scoped to the user through
        their item.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item.
            archived_at: The time the sizes were archived at.
        """
        self._connection.execute(
            tstring(t"""
                UPDATE item_sizes
                SET archived_at = NULL
                FROM items
                WHERE item_sizes.item_id = items.id
                    AND items.user_id = {user_id}
                    AND items.id = {item_id}
                    AND item_sizes.archived_at = {archived_at}
            """)
        )

    def delete(self, user_id: UUID, item_id: UUID) -> bool:
        """Delete one of a user's items, archived or not, with its sizes and tags.

        The database removes the sizes and tag links with the item, and refuses
        to remove a size a transaction line uses.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item to delete.

        Returns:
            Whether the item was deleted, which it isn't if the user has no item
            with that id.

        Raises:
            InUseError: If a transaction line uses one of the item's sizes.
        """
        with translate_sql_constraint_errors(self._connection):
            row = self._connection.execute(
                tstring(t"""
                    DELETE FROM items
                    WHERE user_id = {user_id} AND id = {item_id}
                    RETURNING id
                """)
            ).first()
        return row is not None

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

    def _lock_item_category_of_item(self, user_id: UUID, item_id: UUID) -> None:
        """Lock the item category of one of a user's items, whatever its state.

        The lock is held until the database transaction ends. Does nothing if
        the user has no item with that id.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item.
        """
        self._connection.execute(
            tstring(t"""
                SELECT item_categories.id
                FROM items
                    JOIN item_categories
                        ON items.item_category_id = item_categories.id
                WHERE items.user_id = {user_id} AND items.id = {item_id}
                FOR SHARE OF item_categories
            """)
        )

    def _lock_active_item_category(self, user_id: UUID, item_category_id: UUID) -> None:
        """Lock one of a user's item categories, checking it is active.

        The lock is held until the database transaction ends, so an archive of
        the item category that is in progress is waited for and seen, and one
        that starts later waits for the transaction and then archives its items,
        rather than an item being left active in an archived item category.

        Args:
            user_id: The id of the user who owns the item category.
            item_category_id: The id of the item category.

        Raises:
            InvalidReferenceError: If the item category isn't one of the user's
                active item categories.
        """
        row = self._connection.execute(
            tstring(t"""
                SELECT id
                FROM item_categories
                WHERE user_id = {user_id}
                    AND id = {item_category_id}
                    AND archived_at IS NULL
                FOR SHARE
            """)
        ).first()
        if row is None:
            raise InvalidReferenceError(frozenset({item_category_id}))

    def _select_sizes(
        self,
        user_id: UUID,
        item_id: UUID,
        archived: ArchivedFilter | Literal["current"],
    ) -> tuple[ItemSize, ...]:
        """Find the sizes of one of a user's items, chosen by their archive state.

        Sizes have no owner of their own, so they're scoped to the user through
        their item.

        Args:
            user_id: The id of the user who owns the item.
            item_id: The id of the item.
            archived: Which sizes to find: active ones, archived ones, both, or
                with ``"current"`` those that apply to the item, which are an
                active item's active sizes or an archived item's sizes archived
                with it.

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
                    AND CASE {archived}
                        WHEN 'false' THEN item_sizes.archived_at IS NULL
                        WHEN 'true' THEN item_sizes.archived_at IS NOT NULL
                        WHEN 'all' THEN true
                        WHEN 'current' THEN item_sizes.archived_at
                            IS NOT DISTINCT FROM items.archived_at
                    END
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

    def _item_with_category(self, row: Row[Any]) -> ItemWithCategory:
        """Build an item with its item category from a row of the item list.

        Args:
            row: A row holding the item's ``id``, ``name``, ``item_category_id``
                and ``archived_at``, and its category's ``item_category_name``
                and ``item_category_archived_at``.

        Returns:
            The item, with a reference to its item category.
        """
        item_category = Reference(
            id=row.item_category_id,
            name=row.item_category_name,
            archived_at=row.item_category_archived_at,
        )
        return ItemWithCategory(self._item(row), item_category)
