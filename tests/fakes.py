"""Fake data-access repositories that record what is written, for service tests."""

from collections.abc import Iterable
from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

from app.core.errors import ArchivedError, NameConflictError
from app.domain.item_categories import ItemCategory, ItemCategoryCriteria
from app.domain.lists import LookupResourceCriteria, NameSort, RecordPage
from app.domain.payees import Payee
from app.domain.references import Reference
from app.domain.tags import Tag
from app.domain.transaction_categories import (
    CategoryType,
    TransactionCategory,
    TransactionCategoryCriteria,
)
from app.domain.users import User
from app.repositories.item_categories import ItemCategoryRepository
from app.repositories.items import ItemRepository
from app.repositories.payees import PayeeRepository
from app.repositories.tags import TagRepository
from app.repositories.transaction_categories import TransactionCategoryRepository
from app.repositories.users import UserRepository

# The user the service tests act for, another user whose records that user can't
# reach, and an id no record has.
USER_ID = UUID("0192f0c4-0000-7000-8000-000000000001")
OTHER_USER_ID = UUID("0192f0c4-0000-7000-8000-000000000002")
UNKNOWN_ID = UUID("0192f0c4-0000-7000-8000-0000000000ff")

# The time the fake repositories archive records at.
NOW = datetime(2026, 11, 2, tzinfo=UTC)


class FakePayeeRepository(PayeeRepository):
    """Keeps payees in memory, by id, with the id of the user who owns each.

    Refuses a name the user already has, ignoring case, and any change to an
    archived payee, as the database does. Archives payees at ``now``. Lists
    every one of the user's payees on one page, recording the criteria it was
    given rather than applying them.
    """

    def __init__(self) -> None:
        self.payees: dict[UUID, tuple[UUID, Payee]] = {}
        self.list_criteria: LookupResourceCriteria[NameSort] | None = None
        self.now = NOW

    def create(self, user_id: UUID, name: str) -> Payee:
        if self.get_by_name(user_id, name) is not None:
            raise NameConflictError
        payee = Payee(id=uuid4(), name=name, archived_at=None)
        self.payees[payee.id] = (user_id, payee)
        return payee

    def get(self, user_id: UUID, payee_id: UUID) -> Payee | None:
        owner, payee = self.payees.get(payee_id, (None, None))
        return payee if owner == user_id else None

    def update(self, user_id: UUID, payee_id: UUID, name: str) -> Payee | None:
        payee = self.get(user_id, payee_id)
        if payee is None:
            return None
        if payee.archived_at is not None:
            raise ArchivedError
        clash = self.get_by_name(user_id, name)
        if clash is not None and clash.id != payee_id:
            raise NameConflictError
        updated = replace(payee, name=name)
        self.payees[payee_id] = (user_id, updated)
        return updated

    def archive(self, user_id: UUID, payee_id: UUID) -> Payee | None:
        payee = self.get(user_id, payee_id)
        if payee is None or payee.archived_at is not None:
            return None
        archived = replace(payee, archived_at=self.now)
        self.payees[payee_id] = (user_id, archived)
        return archived

    def unarchive(self, user_id: UUID, payee_id: UUID) -> Payee | None:
        payee = self.get(user_id, payee_id)
        if payee is None or payee.archived_at is None:
            return None
        unarchived = replace(payee, archived_at=None)
        self.payees[payee_id] = (user_id, unarchived)
        return unarchived

    def delete(self, user_id: UUID, payee_id: UUID) -> bool:
        if self.get(user_id, payee_id) is None:
            return False
        del self.payees[payee_id]
        return True

    def list(
        self, user_id: UUID, criteria: LookupResourceCriteria[NameSort]
    ) -> RecordPage[Payee]:
        self.list_criteria = criteria
        payees = [payee for owner, payee in self.payees.values() if owner == user_id]
        return RecordPage(payees, len(payees))

    def get_by_name(self, user_id: UUID, name: str) -> Payee | None:
        return next(
            (
                payee
                for owner, payee in self.payees.values()
                if owner == user_id and payee.name.lower() == name.lower()
            ),
            None,
        )


class FakeTagRepository(TagRepository):
    """Keeps tags in memory, by id, with the id of the user who owns each.

    Refuses a name the user already has, ignoring case, as the database does.
    Lists every one of the user's tags on one page, recording the criteria it
    was given rather than applying them.
    """

    def __init__(self) -> None:
        self.tags: dict[UUID, tuple[UUID, Tag]] = {}
        self.list_criteria: LookupResourceCriteria[NameSort] | None = None

    def create(self, user_id: UUID, name: str) -> Tag:
        if self.get_by_name(user_id, name) is not None:
            raise NameConflictError
        tag = Tag(id=uuid4(), name=name)
        self.tags[tag.id] = (user_id, tag)
        return tag

    def get(self, user_id: UUID, tag_id: UUID) -> Tag | None:
        owner, tag = self.tags.get(tag_id, (None, None))
        return tag if owner == user_id else None

    def update(self, user_id: UUID, tag_id: UUID, name: str) -> Tag | None:
        tag = self.get(user_id, tag_id)
        if tag is None:
            return None
        clash = self.get_by_name(user_id, name)
        if clash is not None and clash.id != tag_id:
            raise NameConflictError
        updated = replace(tag, name=name)
        self.tags[tag_id] = (user_id, updated)
        return updated

    def delete(self, user_id: UUID, tag_id: UUID) -> bool:
        if self.get(user_id, tag_id) is None:
            return False
        del self.tags[tag_id]
        return True

    def list(
        self, user_id: UUID, criteria: LookupResourceCriteria[NameSort]
    ) -> RecordPage[Tag]:
        self.list_criteria = criteria
        tags = [tag for owner, tag in self.tags.values() if owner == user_id]
        return RecordPage(tags, len(tags))

    def get_by_name(self, user_id: UUID, name: str) -> Tag | None:
        return next(
            (
                tag
                for owner, tag in self.tags.values()
                if owner == user_id and tag.name.lower() == name.lower()
            ),
            None,
        )


class FakeTransactionCategoryRepository(TransactionCategoryRepository):
    """Keeps transaction categories in memory, by id, with each owner's id.

    Refuses a name the user already has, ignoring case, and any change to an
    archived category, as the database does. Archives categories at ``now``.
    Lists every one of the user's categories on one page, recording the
    criteria it was given rather than applying them.
    """

    def __init__(self) -> None:
        self.transaction_categories: dict[UUID, tuple[UUID, TransactionCategory]] = {}
        self.list_criteria: TransactionCategoryCriteria | None = None
        self.now = NOW

    def create(
        self, user_id: UUID, name: str, category_type: CategoryType
    ) -> TransactionCategory:
        if self.get_by_name(user_id, name) is not None:
            raise NameConflictError
        category = TransactionCategory(
            id=uuid4(), name=name, type=category_type, archived_at=None
        )
        self.transaction_categories[category.id] = (user_id, category)
        return category

    def archive(self, user_id: UUID, category_id: UUID) -> TransactionCategory | None:
        category = self.get(user_id, category_id)
        if category is None or category.archived_at is not None:
            return None
        archived = replace(category, archived_at=self.now)
        self.transaction_categories[category_id] = (user_id, archived)
        return archived

    def unarchive(self, user_id: UUID, category_id: UUID) -> TransactionCategory | None:
        category = self.get(user_id, category_id)
        if category is None or category.archived_at is None:
            return None
        unarchived = replace(category, archived_at=None)
        self.transaction_categories[category_id] = (user_id, unarchived)
        return unarchived

    def delete(self, user_id: UUID, category_id: UUID) -> bool:
        if self.get(user_id, category_id) is None:
            return False
        del self.transaction_categories[category_id]
        return True

    def list(
        self, user_id: UUID, criteria: TransactionCategoryCriteria
    ) -> RecordPage[TransactionCategory]:
        self.list_criteria = criteria
        categories = [
            category
            for owner, category in self.transaction_categories.values()
            if owner == user_id
        ]
        return RecordPage(categories, len(categories))

    def get(self, user_id: UUID, category_id: UUID) -> TransactionCategory | None:
        owner, category = self.transaction_categories.get(category_id, (None, None))
        return category if owner == user_id else None

    def invalid_ids(
        self, user_id: UUID, category_ids: Iterable[UUID]
    ) -> frozenset[UUID]:
        return frozenset(
            category_id
            for category_id in category_ids
            if (category := self.get(user_id, category_id)) is None
            or category.archived_at is not None
        )

    def update(
        self, user_id: UUID, category_id: UUID, name: str
    ) -> TransactionCategory | None:
        category = self.get(user_id, category_id)
        if category is None:
            return None
        if category.archived_at is not None:
            raise ArchivedError
        clash = self.get_by_name(user_id, name)
        if clash is not None and clash.id != category_id:
            raise NameConflictError
        updated = replace(category, name=name)
        self.transaction_categories[category_id] = (user_id, updated)
        return updated

    def get_by_name(self, user_id: UUID, name: str) -> TransactionCategory | None:
        return next(
            (
                category
                for owner, category in self.transaction_categories.values()
                if owner == user_id and category.name.lower() == name.lower()
            ),
            None,
        )


class FakeItemCategoryRepository(ItemCategoryRepository):
    """Keeps item categories in memory, by id, with each owner's id.

    Keeps each transaction category link with its archive time, by its pair of
    category ids. Refuses a name the user already has, ignoring case, as the
    database does. Reads the linked transaction categories from the fake
    transaction category repository it's given. Refuses renaming an archived
    category, as the database does, and archives categories and links at
    ``now``.
    Lists every one of the user's categories on one page, recording the
    criteria it was given rather than applying them.
    """

    def __init__(
        self, transaction_category_repo: FakeTransactionCategoryRepository
    ) -> None:
        self.item_categories: dict[UUID, tuple[UUID, ItemCategory]] = {}
        self.links: dict[tuple[UUID, UUID], datetime | None] = {}
        self.list_criteria: ItemCategoryCriteria | None = None
        self.transaction_category_repo = transaction_category_repo
        self.now = NOW

    def create(self, user_id: UUID, name: str) -> ItemCategory:
        if self.get_by_name(user_id, name) is not None:
            raise NameConflictError
        category = ItemCategory(id=uuid4(), name=name, archived_at=None)
        self.item_categories[category.id] = (user_id, category)
        return category

    def get(self, user_id: UUID, item_category_id: UUID) -> ItemCategory | None:
        owner, category = self.item_categories.get(item_category_id, (None, None))
        return category if owner == user_id else None

    def get_by_name(self, user_id: UUID, name: str) -> ItemCategory | None:
        return next(
            (
                category
                for owner, category in self.item_categories.values()
                if owner == user_id and category.name.lower() == name.lower()
            ),
            None,
        )

    def update(
        self, user_id: UUID, item_category_id: UUID, name: str
    ) -> ItemCategory | None:
        category = self.get(user_id, item_category_id)
        if category is None:
            return None
        if category.archived_at is not None:
            raise ArchivedError
        clash = self.get_by_name(user_id, name)
        if clash is not None and clash.id != item_category_id:
            raise NameConflictError
        updated = replace(category, name=name)
        self.item_categories[item_category_id] = (user_id, updated)
        return updated

    def archive(
        self, user_id: UUID, item_category_id: UUID
    ) -> tuple[ItemCategory, datetime] | None:
        category = self.get(user_id, item_category_id)
        if category is None or category.archived_at is not None:
            return None
        archived = replace(category, archived_at=self.now)
        self.item_categories[item_category_id] = (user_id, archived)
        return archived, self.now

    def unarchive(
        self, user_id: UUID, item_category_id: UUID
    ) -> tuple[ItemCategory, datetime] | None:
        category = self.get(user_id, item_category_id)
        if category is None or category.archived_at is None:
            return None
        unarchived = replace(category, archived_at=None)
        self.item_categories[item_category_id] = (user_id, unarchived)
        return unarchived, category.archived_at

    def delete(self, user_id: UUID, item_category_id: UUID) -> bool:
        if self.get(user_id, item_category_id) is None:
            return False
        del self.item_categories[item_category_id]
        return True

    def list(
        self, user_id: UUID, criteria: ItemCategoryCriteria
    ) -> RecordPage[ItemCategory]:
        self.list_criteria = criteria
        categories = [
            category
            for owner, category in self.item_categories.values()
            if owner == user_id
        ]
        return RecordPage(categories, len(categories))

    def linked_transaction_categories(
        self, user_id: UUID, item_category_id: UUID
    ) -> tuple[Reference, ...]:
        if self.get(user_id, item_category_id) is None:
            return ()
        categories = self.transaction_category_repo.transaction_categories
        linked = (
            categories[transaction_category_id][1]
            for (linked_id, transaction_category_id), archived_at in (
                self.links.items()
            )
            if linked_id == item_category_id and archived_at is None
        )
        active = sorted(
            (category for category in linked if category.archived_at is None),
            key=lambda category: (category.name.lower(), category.id),
        )
        return tuple(
            Reference(id=category.id, name=category.name, archived_at=None)
            for category in active
        )

    def set_transaction_categories(
        self,
        user_id: UUID,
        item_category_id: UUID,
        transaction_category_ids: Iterable[UUID],
    ) -> None:
        if self.get(user_id, item_category_id) is None:
            return
        wanted = set(transaction_category_ids)
        categories = self.transaction_category_repo.transaction_categories
        for (linked_id, transaction_category_id), archived_at in list(
            self.links.items()
        ):
            if (
                linked_id == item_category_id
                and transaction_category_id not in wanted
                and archived_at is None
                and categories[transaction_category_id][1].archived_at is None
            ):
                self.links[linked_id, transaction_category_id] = self.now
        for transaction_category_id in wanted:
            self.links[item_category_id, transaction_category_id] = None


class FakeItemRepository(ItemRepository):
    """Keeps items and their sizes in memory, by id, with their archive times.

    Keeps each item with its owner's id and its item category's id, and each
    size with its item's id. Archives and unarchives a category's items and
    their sizes as the database does.
    """

    def __init__(self) -> None:
        self.items: dict[UUID, tuple[UUID, UUID, datetime | None]] = {}
        self.sizes: dict[UUID, tuple[UUID, datetime | None]] = {}

    def archive_in_category(
        self, user_id: UUID, item_category_id: UUID, archived_at: datetime
    ) -> None:
        self._move_archive_times(user_id, item_category_id, None, archived_at)

    def unarchive_in_category(
        self, user_id: UUID, item_category_id: UUID, archived_at: datetime
    ) -> None:
        self._move_archive_times(user_id, item_category_id, archived_at, None)

    def _move_archive_times(
        self,
        user_id: UUID,
        item_category_id: UUID,
        old: datetime | None,
        new: datetime | None,
    ) -> None:
        item_ids = {
            item_id
            for item_id, (owner, category_id, archived_at) in self.items.items()
            if owner == user_id
            and category_id == item_category_id
            and archived_at == old
        }
        for size_id, (item_id, archived_at) in self.sizes.items():
            if item_id in item_ids and archived_at == old:
                self.sizes[size_id] = (item_id, new)
        for item_id in item_ids:
            self.items[item_id] = (user_id, item_category_id, new)


class FakeUserRepository(UserRepository):
    """Keeps users in memory, by id."""

    def __init__(self) -> None:
        self.users: dict[UUID, User] = {}

    def get(self, user_id: UUID) -> User | None:
        return self.users.get(user_id)

    def create(self, user_id: UUID, name: str) -> bool:
        if user_id in self.users:
            return False
        self.users[user_id] = User(id=user_id, name=name)
        return True
