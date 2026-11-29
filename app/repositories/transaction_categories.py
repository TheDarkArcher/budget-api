"""SQL for the ``transaction_categories`` table and its item category links."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import Connection, Row, tstring

from app.core.list_options import NameSort
from app.repositories.lists import LookupResourceCriteria, RecordPage
from app.repositories.sql_errors import translate_sql_constraint_errors
from app.repositories.sql_lists import SQL_NAME_SORTS, SQLLookupResourceLists


# An enum rather than plain strings, as SQLAlchemy casts a string in a t-string
# to VARCHAR, which PostgreSQL doesn't accept as a category_type.
class CategoryType(StrEnum):
    """Whether a transaction category is for income or expenses."""

    INCOME = "income"
    EXPENSE = "expense"


@dataclass(frozen=True)
class TransactionCategory:
    """A transaction category as stored.

    Attributes:
        id: The category's id.
        name: The category's name.
        type: Whether the category is for income or expenses.
        archived_at: When the category was archived, or ``None`` while it's
            active.
    """

    id: UUID
    name: str
    type: CategoryType
    archived_at: datetime | None


@dataclass(frozen=True, kw_only=True)
class TransactionCategoryCriteria(LookupResourceCriteria[NameSort]):
    """Which of a user's transaction categories to list, and which page of them.

    Attributes:
        category_type: The type every listed category must have, or ``None``
            to list both types.
    """

    category_type: CategoryType | None


class TransactionCategoryRepository(ABC):
    """Interface for storing transaction categories and their item category links.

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

    @abstractmethod
    def link_item_category(
        self, transaction_category_id: UUID, item_category_id: UUID
    ) -> None:
        """Link an item category to a transaction category.

        Args:
            transaction_category_id: The transaction category to link.
            item_category_id: The item category to link.

        Raises:
            ArchivedError: If either category is archived.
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

    def link_item_category(
        self, transaction_category_id: UUID, item_category_id: UUID
    ) -> None:
        """Link an item category to a transaction category.

        Args:
            transaction_category_id: The transaction category to link.
            item_category_id: The item category to link.

        Raises:
            ArchivedError: If either category is archived.
        """
        with translate_sql_constraint_errors(self._connection):
            self._connection.execute(
                tstring(t"""
                    INSERT INTO transaction_category_item_categories
                        (transaction_category_id, item_category_id)
                    VALUES ({transaction_category_id}, {item_category_id})
                """)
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
