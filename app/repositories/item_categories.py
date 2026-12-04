"""SQL for the ``item_categories`` table and its transaction category links."""

from abc import ABC, abstractmethod
from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from sqlalchemy import Connection, Row, tstring

from app.domain.item_categories import ItemCategory, ItemCategoryCriteria
from app.domain.lists import RecordPage
from app.domain.references import Reference
from app.repositories.sql_errors import translate_sql_constraint_errors
from app.repositories.sql_lists import SQL_NAME_SORTS, SQLLookupResourceLists


class ItemCategoryRepository(ABC):
    """Interface for storing item categories and their transaction category links.

    Every method that takes a user id is scoped to that user, whose categories
    are the only ones it sees.
    """

    @abstractmethod
    def create(self, user_id: UUID, name: str) -> ItemCategory:
        """Create an active item category.

        Args:
            user_id: The id of the user who owns the category.
            name: The category's name.

        Returns:
            The new category.

        Raises:
            NameConflictError: If the user has another category with the name.
        """

    @abstractmethod
    def get(self, user_id: UUID, item_category_id: UUID) -> ItemCategory | None:
        """Find one of a user's item categories, archived or not.

        Args:
            user_id: The id of the user who owns the category.
            item_category_id: The id of the category to find.

        Returns:
            The category, or ``None`` if the user has no category with that id.
        """

    @abstractmethod
    def get_by_name(self, user_id: UUID, name: str) -> ItemCategory | None:
        """Find the user's item category with a name, ignoring case.

        Archived categories are included.

        Args:
            user_id: The id of the user who owns the category.
            name: The name to look for.

        Returns:
            The category, or ``None`` if the user has no category with that
            name.
        """

    @abstractmethod
    def update(
        self, user_id: UUID, item_category_id: UUID, name: str
    ) -> ItemCategory | None:
        """Rename one of a user's item categories.

        Args:
            user_id: The id of the user who owns the category.
            item_category_id: The id of the category to rename.
            name: The category's new name.

        Returns:
            The renamed category, or ``None`` if the user has no category with
            that id.

        Raises:
            NameConflictError: If the user has another category with the name.
            ArchivedError: If the category is archived.
        """

    @abstractmethod
    def archive(
        self, user_id: UUID, item_category_id: UUID
    ) -> tuple[ItemCategory, datetime] | None:
        """Archive one of a user's active item categories, leaving its links.

        Args:
            user_id: The id of the user who owns the category.
            item_category_id: The id of the category to archive.

        Returns:
            The archived category and the time it was archived at, or ``None``
            if the user has no active category with that id. The time is the
            category's own ``archived_at``, returned separately in order to
            guarantee type checkers a ``datetime`` and to match ``unarchive``.
            The category's ``archived_at`` is typed ``datetime | None``, which
            makes it unsuitable.
        """

    @abstractmethod
    def unarchive(
        self, user_id: UUID, item_category_id: UUID
    ) -> tuple[ItemCategory, datetime] | None:
        """Unarchive one of a user's archived item categories, leaving its links.

        Args:
            user_id: The id of the user who owns the category.
            item_category_id: The id of the category to unarchive.

        Returns:
            The active category and the time it had been archived at, or
            ``None`` if the user has no archived category with that id.
        """

    @abstractmethod
    def delete(self, user_id: UUID, item_category_id: UUID) -> bool:
        """Delete one of a user's item categories, archived or not, with its links.

        Args:
            user_id: The id of the user who owns the category.
            item_category_id: The id of the category to delete.

        Returns:
            Whether the category was deleted, which it isn't if the user has no
            category with that id.

        Raises:
            InUseError: If an item uses the category, archived or not.
        """

    @abstractmethod
    def list(
        self, user_id: UUID, criteria: ItemCategoryCriteria
    ) -> RecordPage[ItemCategory]:
        """List one page of a user's item categories.

        Args:
            user_id: The id of the user who owns the categories.
            criteria: Which of the categories to list, and which page of them.

        Returns:
            The categories on the page, and how many match in all.
        """

    @abstractmethod
    def linked_transaction_categories(
        self, user_id: UUID, item_category_id: UUID
    ) -> tuple[Reference, ...]:
        """Find the active transaction categories an item category is linked to.

        Links an update removed are left out.

        Args:
            user_id: The id of the user who owns the item category.
            item_category_id: The id of the item category.

        Returns:
            The linked transaction categories, ordered by name ignoring case,
            then id. Empty if there are none, or the user has no item category
            with that id.
        """

    @abstractmethod
    def set_transaction_categories(
        self,
        user_id: UUID,
        item_category_id: UUID,
        transaction_category_ids: Iterable[UUID],
    ) -> None:
        """Set which active transaction categories a user's item category links to.

        Links to active transaction categories that aren't given are archived,
        and links to the given ones are added, or unarchived if an earlier set
        archived them. Links to archived transaction categories are left as
        they are. Does nothing if the user has no item category with that id.

        Args:
            user_id: The id of the user who owns the item category.
            item_category_id: The id of the item category.
            transaction_category_ids: The transaction categories to link it to.

        Raises:
            ArchivedError: If the item category or any of the given
                transaction categories is archived.
        """


class SQLItemCategoryRepository(ItemCategoryRepository):
    """SQL implementation of the item category repository."""

    def __init__(self, connection: Connection) -> None:
        """Create the repository.

        Args:
            connection: The connection every query runs on.
        """
        self._connection = connection

    def create(self, user_id: UUID, name: str) -> ItemCategory:
        """Create an active item category.

        Args:
            user_id: The id of the user who owns the category.
            name: The category's name.

        Returns:
            The new category.

        Raises:
            NameConflictError: If the user has another category with the name.
        """
        with translate_sql_constraint_errors(self._connection):
            row = self._connection.execute(
                tstring(t"""
                    INSERT INTO item_categories (user_id, name)
                    VALUES ({user_id}, {name})
                    RETURNING id, name, archived_at
                """)
            ).one()
        return self._item_category(row)

    def get(self, user_id: UUID, item_category_id: UUID) -> ItemCategory | None:
        """Find one of a user's item categories, archived or not.

        Args:
            user_id: The id of the user who owns the category.
            item_category_id: The id of the category to find.

        Returns:
            The category, or ``None`` if the user has no category with that id.
        """
        row = self._connection.execute(
            tstring(t"""
                SELECT id, name, archived_at
                FROM item_categories
                WHERE user_id = {user_id} AND id = {item_category_id}
            """)
        ).first()
        return None if row is None else self._item_category(row)

    def get_by_name(self, user_id: UUID, name: str) -> ItemCategory | None:
        """Find the user's item category with a name, ignoring case.

        Archived categories are included.

        Args:
            user_id: The id of the user who owns the category.
            name: The name to look for.

        Returns:
            The category, or ``None`` if the user has no category with that
            name.
        """
        row = self._connection.execute(
            tstring(t"""
                SELECT id, name, archived_at
                FROM item_categories
                WHERE user_id = {user_id} AND lower(name) = lower({name})
            """)
        ).first()
        return None if row is None else self._item_category(row)

    def update(
        self, user_id: UUID, item_category_id: UUID, name: str
    ) -> ItemCategory | None:
        """Rename one of a user's item categories.

        Args:
            user_id: The id of the user who owns the category.
            item_category_id: The id of the category to rename.
            name: The category's new name.

        Returns:
            The renamed category, or ``None`` if the user has no category with
            that id.

        Raises:
            NameConflictError: If the user has another category with the name.
            ArchivedError: If the category is archived.
        """
        with translate_sql_constraint_errors(self._connection):
            row = self._connection.execute(
                tstring(t"""
                    UPDATE item_categories
                    SET name = {name}
                    WHERE user_id = {user_id} AND id = {item_category_id}
                    RETURNING id, name, archived_at
                """)
            ).first()
        return None if row is None else self._item_category(row)

    def archive(
        self, user_id: UUID, item_category_id: UUID
    ) -> tuple[ItemCategory, datetime] | None:
        """Archive one of a user's active item categories, leaving its links.

        Args:
            user_id: The id of the user who owns the category.
            item_category_id: The id of the category to archive.

        Returns:
            The archived category and the time it was archived at, or ``None``
            if the user has no active category with that id. The time is the
            category's own ``archived_at``, returned separately in order to
            guarantee type checkers a ``datetime`` and to match ``unarchive``.
            The category's ``archived_at`` is typed ``datetime | None``, which
            makes it unsuitable.
        """
        row = self._connection.execute(
            tstring(t"""
                UPDATE item_categories
                SET archived_at = now()
                WHERE user_id = {user_id}
                    AND id = {item_category_id}
                    AND archived_at IS NULL
                RETURNING id, name, archived_at
            """)
        ).first()
        return None if row is None else (self._item_category(row), row.archived_at)

    def unarchive(
        self, user_id: UUID, item_category_id: UUID
    ) -> tuple[ItemCategory, datetime] | None:
        """Unarchive one of a user's archived item categories, leaving its links.

        Args:
            user_id: The id of the user who owns the category.
            item_category_id: The id of the category to unarchive.

        Returns:
            The active category and the time it had been archived at, or
            ``None`` if the user has no archived category with that id.
        """
        # Locking the category as it's found means that of two concurrent
        # unarchives, only one finds it archived and returns its archive time.
        row = self._connection.execute(
            tstring(t"""
                WITH archived_category AS (
                    SELECT id, archived_at
                    FROM item_categories
                    WHERE user_id = {user_id}
                        AND id = {item_category_id}
                        AND archived_at IS NOT NULL
                    FOR UPDATE
                )
                UPDATE item_categories
                SET archived_at = NULL
                FROM archived_category
                WHERE item_categories.id = archived_category.id
                RETURNING
                    item_categories.id,
                    item_categories.name,
                    item_categories.archived_at,
                    archived_category.archived_at AS previous_archived_at
            """)
        ).first()
        if row is None:
            return None
        return self._item_category(row), row.previous_archived_at

    def delete(self, user_id: UUID, item_category_id: UUID) -> bool:
        """Delete one of a user's item categories, archived or not, with its links.

        Args:
            user_id: The id of the user who owns the category.
            item_category_id: The id of the category to delete.

        Returns:
            Whether the category was deleted, which it isn't if the user has no
            category with that id.

        Raises:
            InUseError: If an item uses the category, archived or not.
        """
        with translate_sql_constraint_errors(self._connection):
            row = self._connection.execute(
                tstring(t"""
                    DELETE FROM item_categories
                    WHERE user_id = {user_id} AND id = {item_category_id}
                    RETURNING id
                """)
            ).first()
        return row is not None

    def list(
        self, user_id: UUID, criteria: ItemCategoryCriteria
    ) -> RecordPage[ItemCategory]:
        """List one page of a user's item categories.

        The transaction category filter matches through links an update
        hasn't removed, whether or not either category is archived. The links
        have no owner of their own, so they're scoped to the user through
        their item category.

        Args:
            user_id: The id of the user who owns the categories.
            criteria: Which of the categories to list, and which page of them.

        Returns:
            The categories on the page, and how many match in all.
        """
        link_filter = (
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
        categories = tstring(t"""
            SELECT id, name, archived_at
            FROM item_categories
            WHERE user_id = {user_id} {link_filter}
        """)
        page = SQLLookupResourceLists(self._connection, SQL_NAME_SORTS).fetch_page(
            categories, criteria
        )
        return RecordPage(
            [self._item_category(row) for row in page.records], page.total_items
        )

    def set_transaction_categories(
        self,
        user_id: UUID,
        item_category_id: UUID,
        transaction_category_ids: Iterable[UUID],
    ) -> None:
        """Set which active transaction categories a user's item category links to.

        Links to active transaction categories that aren't given are archived,
        and links to the given ones are added, or unarchived if an earlier set
        archived them. Links to archived transaction categories are left
        as they are. The links have no owner of their own, so they're scoped to
        the user through their item category.

        Args:
            user_id: The id of the user who owns the item category.
            item_category_id: The id of the item category.
            transaction_category_ids: The transaction categories to link it to.

        Raises:
            ArchivedError: If the item category or any of the given
                transaction categories is archived.
        """
        ids = list(transaction_category_ids)
        with translate_sql_constraint_errors(self._connection):
            self._connection.execute(
                tstring(t"""
                    UPDATE transaction_category_item_categories
                    SET archived_at = now()
                    FROM item_categories, transaction_categories
                    WHERE transaction_category_item_categories.item_category_id
                            = item_categories.id
                        AND transaction_category_item_categories.transaction_category_id
                            = transaction_categories.id
                        AND item_categories.user_id = {user_id}
                        AND item_categories.id = {item_category_id}
                        AND transaction_category_item_categories.archived_at IS NULL
                        AND transaction_categories.archived_at IS NULL
                        AND transaction_category_item_categories.transaction_category_id
                            != ALL (CAST({ids} AS uuid[]))
                """)
            )
            self._connection.execute(
                tstring(t"""
                    INSERT INTO transaction_category_item_categories
                        (transaction_category_id, item_category_id)
                    SELECT transaction_category_id, item_categories.id
                    FROM item_categories
                        CROSS JOIN unnest(CAST({ids} AS uuid[]))
                            AS transaction_category_id
                    WHERE item_categories.user_id = {user_id}
                        AND item_categories.id = {item_category_id}
                    ON CONFLICT (transaction_category_id, item_category_id)
                    DO UPDATE SET archived_at = NULL
                    WHERE transaction_category_item_categories.archived_at IS NOT NULL
                """)
            )

    def linked_transaction_categories(
        self, user_id: UUID, item_category_id: UUID
    ) -> tuple[Reference, ...]:
        """Find the active transaction categories an item category is linked to.

        Links an update removed are left out. The links have no owner of their
        own, so they're scoped to the user through their item category.

        Args:
            user_id: The id of the user who owns the item category.
            item_category_id: The id of the item category.

        Returns:
            The linked transaction categories, ordered by name ignoring case,
            then id. Empty if there are none, or the user has no item category
            with that id.
        """
        rows = self._connection.execute(
            tstring(t"""
                SELECT
                    transaction_categories.id,
                    transaction_categories.name,
                    transaction_categories.archived_at
                FROM transaction_category_item_categories
                    JOIN item_categories
                        ON transaction_category_item_categories.item_category_id
                            = item_categories.id
                    JOIN transaction_categories
                        ON transaction_category_item_categories.transaction_category_id
                            = transaction_categories.id
                WHERE item_categories.user_id = {user_id}
                    AND item_categories.id = {item_category_id}
                    AND transaction_category_item_categories.archived_at IS NULL
                    AND transaction_categories.archived_at IS NULL
                ORDER BY lower(transaction_categories.name), transaction_categories.id
            """)
        )
        return tuple(
            Reference(id=row.id, name=row.name, archived_at=row.archived_at)
            for row in rows
        )

    def _item_category(
        self, row: Row[tuple[UUID, str, datetime | None]]
    ) -> ItemCategory:
        """Build an item category from a row of the ``item_categories`` table.

        Args:
            row: A row holding the category's ``id``, ``name`` and ``archived_at``.

        Returns:
            The item category.
        """
        return ItemCategory(id=row.id, name=row.name, archived_at=row.archived_at)
