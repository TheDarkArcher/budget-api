"""SQL for the ``transaction_categories`` table."""

from abc import ABC, abstractmethod
from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from sqlalchemy import Connection, Row, tstring

from app.domain.lists import RecordPage
from app.domain.transaction_categories import (
    CategoryType,
    TransactionCategory,
    TransactionCategoryCriteria,
)
from app.repositories.sql_errors import translate_sql_constraint_errors
from app.repositories.sql_lists import SQL_NAME_SORTS, SQLLookupResourceLists


class TransactionCategoryRepository(ABC):
    """Interface for storing transaction categories.

    Every method that takes a user id is scoped to that user, whose categories
    are the only ones it sees.
    """

    @abstractmethod
    def create(
        self, user_id: UUID, name: str, category_type: CategoryType
    ) -> TransactionCategory:
        """Create an active transaction category.

        Args:
            user_id: The id of the user who owns the category.
            name: The category's name.
            category_type: Whether the category is for income or expenses.

        Returns:
            The new category.

        Raises:
            NameConflictError: If the user has another category with the name.
        """

    @abstractmethod
    def get(self, user_id: UUID, category_id: UUID) -> TransactionCategory | None:
        """Find one of a user's transaction categories, archived or not.

        Args:
            user_id: The id of the user who owns the category.
            category_id: The id of the category to find.

        Returns:
            The category, or ``None`` if the user has no category with that id.
        """

    @abstractmethod
    def get_by_name(self, user_id: UUID, name: str) -> TransactionCategory | None:
        """Find the user's transaction category with a name, ignoring case.

        Archived categories are included.

        Args:
            user_id: The id of the user who owns the category.
            name: The name to look for.

        Returns:
            The category, or ``None`` if the user has no category with that
            name.
        """

    @abstractmethod
    def invalid_ids(
        self, user_id: UUID, category_ids: Iterable[UUID]
    ) -> frozenset[UUID]:
        """Find which ids aren't valid ids for a user's active transaction categories.

        Args:
            user_id: The id of the user who must own the categories.
            category_ids: The ids to check.

        Returns:
            The ids that are unknown, for another user's category or an archived
            category.
        """

    @abstractmethod
    def lock_all(self, user_id: UUID) -> None:
        """Lock all of a user's transaction categories, archived or not.

        The locks are held until the unit of work ends. Call it before creating or
        updating an item category, so the transaction categories are locked before
        the item category and its links. An update needs all of them locked, because
        a concurrent update could link the item category to any of them. A create
        needs only the ones it links to, but locks them all to share this method.

        Args:
            user_id: The id of the user who owns the categories.
        """

    @abstractmethod
    def update(
        self, user_id: UUID, category_id: UUID, name: str
    ) -> TransactionCategory | None:
        """Rename one of a user's transaction categories.

        Args:
            user_id: The id of the user who owns the category.
            category_id: The id of the category to rename.
            name: The category's new name.

        Returns:
            The renamed category, or ``None`` if the user has no category with
            that id.

        Raises:
            NameConflictError: If the user has another category with the name.
            ArchivedError: If the category is archived.
        """

    @abstractmethod
    def archive(self, user_id: UUID, category_id: UUID) -> TransactionCategory | None:
        """Archive one of a user's active transaction categories.

        Its item category links are left as they are.

        Args:
            user_id: The id of the user who owns the category.
            category_id: The id of the category to archive.

        Returns:
            The archived category, or ``None`` if the user has no active
            category with that id.
        """

    @abstractmethod
    def unarchive(self, user_id: UUID, category_id: UUID) -> TransactionCategory | None:
        """Unarchive one of a user's archived transaction categories.

        Its item category links are left as they are.

        Args:
            user_id: The id of the user who owns the category.
            category_id: The id of the category to unarchive.

        Returns:
            The active category, or ``None`` if the user has no archived
            category with that id.
        """

    @abstractmethod
    def delete(self, user_id: UUID, category_id: UUID) -> bool:
        """Delete one of a user's transaction categories, archived or not.

        Its item category links are deleted with it.

        Args:
            user_id: The id of the user who owns the category.
            category_id: The id of the category to delete.

        Returns:
            Whether the category was deleted, which it isn't if the user has no
            category with that id.

        Raises:
            InUseError: If a transaction uses the category, or, when nothing
                does, the category is active and has an active link to an
                active item category.
        """

    @abstractmethod
    def list(
        self, user_id: UUID, criteria: TransactionCategoryCriteria
    ) -> RecordPage[TransactionCategory]:
        """List one page of a user's transaction categories.

        Args:
            user_id: The id of the user who owns the categories.
            criteria: Which of the categories to list, and which page of them.

        Returns:
            The categories on the page, and how many match in all.
        """


class SQLTransactionCategoryRepository(TransactionCategoryRepository):
    """SQL implementation of the transaction category repository."""

    def __init__(self, connection: Connection) -> None:
        """Create the repository.

        Args:
            connection: The connection every query runs on.
        """
        self._connection = connection

    def create(
        self, user_id: UUID, name: str, category_type: CategoryType
    ) -> TransactionCategory:
        """Create an active transaction category.

        Args:
            user_id: The id of the user who owns the category.
            name: The category's name.
            category_type: Whether the category is for income or expenses.

        Returns:
            The new category.

        Raises:
            NameConflictError: If the user has another category with the name.
        """
        with translate_sql_constraint_errors(self._connection):
            row = self._connection.execute(
                tstring(t"""
                    INSERT INTO transaction_categories (user_id, name, type)
                    VALUES ({user_id}, {name}, {category_type})
                    RETURNING id, name, type, archived_at
                """)
            ).one()
        return self._transaction_category(row)

    def get(self, user_id: UUID, category_id: UUID) -> TransactionCategory | None:
        """Find one of a user's transaction categories, archived or not.

        Args:
            user_id: The id of the user who owns the category.
            category_id: The id of the category to find.

        Returns:
            The category, or ``None`` if the user has no category with that id.
        """
        row = self._connection.execute(
            tstring(t"""
                SELECT id, name, type, archived_at
                FROM transaction_categories
                WHERE user_id = {user_id} AND id = {category_id}
            """)
        ).first()
        return None if row is None else self._transaction_category(row)

    def get_by_name(self, user_id: UUID, name: str) -> TransactionCategory | None:
        """Find the user's transaction category with a name, ignoring case.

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
                SELECT id, name, type, archived_at
                FROM transaction_categories
                WHERE user_id = {user_id} AND lower(name) = lower({name})
            """)
        ).first()
        return None if row is None else self._transaction_category(row)

    def invalid_ids(
        self, user_id: UUID, category_ids: Iterable[UUID]
    ) -> frozenset[UUID]:
        """Find which ids aren't valid ids for a user's active transaction categories.

        Args:
            user_id: The id of the user who must own the categories.
            category_ids: The ids to check.

        Returns:
            The ids that are unknown, for another user's category or an archived
            category.
        """
        ids = list(category_ids)
        invalid = self._connection.execute(
            tstring(t"""
                SELECT requested_id
                FROM unnest({ids}::uuid[]) AS requested_id
                WHERE NOT EXISTS (
                    SELECT FROM transaction_categories
                    WHERE transaction_categories.id = requested_id
                        AND transaction_categories.user_id = {user_id}
                        AND transaction_categories.archived_at IS NULL
                )
            """)
        ).scalars()
        return frozenset(invalid)

    def lock_all(self, user_id: UUID) -> None:
        """Lock all of a user's transaction categories, archived or not.

        The locks are held until the unit of work ends. Call it before creating or
        updating an item category, so the transaction categories are locked before
        the item category and its links. An update needs all of them locked, because
        a concurrent update could link the item category to any of them. A create
        needs only the ones it links to, but locks them all to share this method.

        Args:
            user_id: The id of the user who owns the categories.
        """
        self._connection.execute(
            tstring(t"""
                SELECT id
                FROM transaction_categories
                WHERE user_id = {user_id}
                ORDER BY id
                FOR SHARE
            """)
        )

    def update(
        self, user_id: UUID, category_id: UUID, name: str
    ) -> TransactionCategory | None:
        """Rename one of a user's transaction categories.

        Args:
            user_id: The id of the user who owns the category.
            category_id: The id of the category to rename.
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
                    UPDATE transaction_categories
                    SET name = {name}
                    WHERE user_id = {user_id} AND id = {category_id}
                    RETURNING id, name, type, archived_at
                """)
            ).first()
        return None if row is None else self._transaction_category(row)

    def archive(self, user_id: UUID, category_id: UUID) -> TransactionCategory | None:
        """Archive one of a user's active transaction categories.

        Its item category links are left as they are.

        Args:
            user_id: The id of the user who owns the category.
            category_id: The id of the category to archive.

        Returns:
            The archived category, or ``None`` if the user has no active
            category with that id.
        """
        row = self._connection.execute(
            tstring(t"""
                UPDATE transaction_categories
                SET archived_at = now()
                WHERE user_id = {user_id}
                    AND id = {category_id}
                    AND archived_at IS NULL
                RETURNING id, name, type, archived_at
            """)
        ).first()
        return None if row is None else self._transaction_category(row)

    def unarchive(self, user_id: UUID, category_id: UUID) -> TransactionCategory | None:
        """Unarchive one of a user's archived transaction categories.

        Its item category links are left as they are.

        Args:
            user_id: The id of the user who owns the category.
            category_id: The id of the category to unarchive.

        Returns:
            The active category, or ``None`` if the user has no archived
            category with that id.
        """
        row = self._connection.execute(
            tstring(t"""
                UPDATE transaction_categories
                SET archived_at = NULL
                WHERE user_id = {user_id}
                    AND id = {category_id}
                    AND archived_at IS NOT NULL
                RETURNING id, name, type, archived_at
            """)
        ).first()
        return None if row is None else self._transaction_category(row)

    def delete(self, user_id: UUID, category_id: UUID) -> bool:
        """Delete one of a user's transaction categories, archived or not.

        Its item category links are deleted with it.

        Args:
            user_id: The id of the user who owns the category.
            category_id: The id of the category to delete.

        Returns:
            Whether the category was deleted, which it isn't if the user has no
            category with that id.

        Raises:
            InUseError: If a transaction uses the category, or, when nothing
                does, the category is active and has an active link to an
                active item category.
        """
        with translate_sql_constraint_errors(self._connection):
            row = self._connection.execute(
                tstring(t"""
                    DELETE FROM transaction_categories
                    WHERE user_id = {user_id} AND id = {category_id}
                    RETURNING id
                """)
            ).first()
        return row is not None

    def list(
        self, user_id: UUID, criteria: TransactionCategoryCriteria
    ) -> RecordPage[TransactionCategory]:
        """List one page of a user's transaction categories.

        Args:
            user_id: The id of the user who owns the categories.
            criteria: Which of the categories to list, and which page of them.

        Returns:
            The categories on the page, and how many match in all.
        """
        type_filter = (
            tstring(t"")
            if criteria.category_type is None
            else tstring(t"AND type = {criteria.category_type}")
        )
        categories = tstring(t"""
            SELECT id, name, type, archived_at
            FROM transaction_categories
            WHERE user_id = {user_id} {type_filter}
        """)
        page = SQLLookupResourceLists(self._connection, SQL_NAME_SORTS).fetch_page(
            categories, criteria
        )
        return RecordPage(
            [self._transaction_category(row) for row in page.records],
            page.total_items,
        )

    def _transaction_category(
        self, row: Row[tuple[UUID, str, str, datetime | None]]
    ) -> TransactionCategory:
        """Build a transaction category from a row of its table.

        Args:
            row: A row holding the category's ``id``, ``name``, ``type`` and
                ``archived_at``.

        Returns:
            The transaction category.
        """
        return TransactionCategory(
            id=row.id,
            name=row.name,
            type=CategoryType(row.type),
            archived_at=row.archived_at,
        )
