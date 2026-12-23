"""Helpers and values that service tests in more than one module share."""

from app.domain.item_categories import ItemCategory
from app.domain.references import Reference
from app.domain.transaction_categories import TransactionCategory


def expected_record_reference(
    record: TransactionCategory | ItemCategory,
) -> Reference:
    """The reference to a record, as a service returns it nested in another."""
    return Reference(id=record.id, name=record.name, archived_at=record.archived_at)
