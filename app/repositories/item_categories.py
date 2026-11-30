"""SQL for the ``item_categories`` table and its transaction category links."""

from abc import ABC, abstractmethod
from datetime import datetime
from uuid import UUID

from sqlalchemy import Connection, Row, tstring

from app.domain.item_categories import ItemCategory
from app.repositories.sql_errors import translate_sql_constraint_errors


class ItemCategoryRepository(ABC):
    """Interface for storing item categories and their transaction category links."""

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
    def link_transaction_category(
        self, item_category_id: UUID, transaction_category_id: UUID
    ) -> None:
        """Link a transaction category to an item category.

        Args:
            item_category_id: The item category to link.
            transaction_category_id: The transaction category to link.

        Raises:
            ArchivedError: If either category is archived.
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

    def link_transaction_category(
        self, item_category_id: UUID, transaction_category_id: UUID
    ) -> None:
        """Link a transaction category to an item category.

        Args:
            item_category_id: The item category to link.
            transaction_category_id: The transaction category to link.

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
