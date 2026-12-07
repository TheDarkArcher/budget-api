"""Fake data-access repositories and the fake database they share, for service tests."""

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import NamedTuple
from uuid import UUID, uuid4

from constants import ARCHIVED_AT

from app.core.errors import ArchivedError, NameConflictError
from app.domain.item_categories import ItemCategory, ItemCategoryCriteria
from app.domain.items import Item, ItemSize, SizeUnit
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


class Owned[RecordT](NamedTuple):
    """A record kept with the id of the user who owns it."""

    user_id: UUID
    record: RecordT


class OwnedByItem[RecordT](NamedTuple):
    """A record kept with the id of the item it belongs to, such as a size."""

    item_id: UUID
    record: RecordT


class CategoryLink(NamedTuple):
    """The pair of ids that keys a link between item and transaction categories."""

    item_category_id: UUID
    transaction_category_id: UUID


@dataclass
class FakeDatabase:
    """Keeps the records the fake repositories share in memory, by id.

    Each fake repository is given the same database, as the SQL repositories
    share a connection, so any of them can read the records the others keep.
    Also holds each category link's archive time, keyed by its pair of category
    ids, and ``now``, the time the fake repositories archive records at. Its
    ``add_*`` and ``archive_*`` methods set up records for tests directly.
    """

    payees: dict[UUID, Owned[Payee]] = field(default_factory=dict)
    tags: dict[UUID, Owned[Tag]] = field(default_factory=dict)
    transaction_categories: dict[UUID, Owned[TransactionCategory]] = field(
        default_factory=dict
    )
    item_categories: dict[UUID, Owned[ItemCategory]] = field(default_factory=dict)
    category_links: dict[CategoryLink, datetime | None] = field(default_factory=dict)
    items: dict[UUID, Owned[Item]] = field(default_factory=dict)
    sizes: dict[UUID, OwnedByItem[ItemSize]] = field(default_factory=dict)
    users: dict[UUID, User] = field(default_factory=dict)
    now: datetime = NOW

    def add_transaction_category(
        self, name: str, user_id: UUID = USER_ID, *, archived: bool = False
    ) -> TransactionCategory:
        """Add an expense category, archived at ``ARCHIVED_AT`` if asked.

        Refuses a name the user already has, ignoring case, as the database does.
        """
        if self.find_by_name(self.transaction_categories, user_id, name) is not None:
            raise NameConflictError
        category = TransactionCategory(
            id=uuid4(),
            name=name,
            type=CategoryType.EXPENSE,
            archived_at=ARCHIVED_AT if archived else None,
        )
        self.transaction_categories[category.id] = Owned(user_id, category)
        return category

    def add_item_category(
        self, name: str, user_id: UUID = USER_ID, *, archived: bool = False
    ) -> ItemCategory:
        """Add an item category, archived at ``ARCHIVED_AT`` if asked.

        Refuses a name the user already has, ignoring case, as the database does.
        """
        if self.find_by_name(self.item_categories, user_id, name) is not None:
            raise NameConflictError
        category = ItemCategory(
            id=uuid4(), name=name, archived_at=ARCHIVED_AT if archived else None
        )
        self.item_categories[category.id] = Owned(user_id, category)
        return category

    def add_item(
        self,
        item_category: ItemCategory,
        name: str,
        user_id: UUID = USER_ID,
        *,
        archived_at: datetime | None = None,
    ) -> Item:
        """Add an item to an item category, archived at ``archived_at`` if given.

        Refuses a name the user already has, ignoring case, as the database does.
        """
        if self.find_by_name(self.items, user_id, name) is not None:
            raise NameConflictError
        item = Item(
            id=uuid4(),
            name=name,
            item_category_id=item_category.id,
            archived_at=archived_at,
        )
        self.items[item.id] = Owned(user_id, item)
        return item

    def add_size(
        self,
        item: Item,
        value: Decimal,
        unit: SizeUnit,
        *,
        archived_at: datetime | None = None,
    ) -> ItemSize:
        """Add a size to an item, archived at ``archived_at`` if given."""
        size = ItemSize(id=uuid4(), value=value, unit=unit, archived_at=archived_at)
        self.sizes[size.id] = OwnedByItem(item.id, size)
        return size

    def archive_payee(self, payee: Payee) -> Payee:
        """Archive a stored payee at ``ARCHIVED_AT``."""
        return self._archive(self.payees, payee)

    def archive_transaction_category(
        self, category: TransactionCategory
    ) -> TransactionCategory:
        """Archive a stored transaction category at ``ARCHIVED_AT``."""
        return self._archive(self.transaction_categories, category)

    def archive_item_category(self, category: ItemCategory) -> ItemCategory:
        """Archive a stored item category at ``ARCHIVED_AT``."""
        return self._archive(self.item_categories, category)

    @staticmethod
    def find_by_name[RecordT: (Payee, Tag, TransactionCategory, ItemCategory, Item)](
        table: dict[UUID, Owned[RecordT]], user_id: UUID, name: str
    ) -> RecordT | None:
        """Find the user's record in a table with a name, ignoring case."""
        return next(
            (
                record
                for owner, record in table.values()
                if owner == user_id and record.name.lower() == name.lower()
            ),
            None,
        )

    @staticmethod
    def _archive[RecordT: (Payee, TransactionCategory, ItemCategory)](
        table: dict[UUID, Owned[RecordT]], record: RecordT
    ) -> RecordT:
        archived = replace(record, archived_at=ARCHIVED_AT)
        table[record.id] = table[record.id]._replace(record=archived)
        return archived


class FakePayeeRepository(PayeeRepository):
    """Keeps payees in the fake database it's given.

    Refuses a name the user already has, ignoring case, and any change to an
    archived payee, as the database does. Archives payees at the database's
    ``now``. Lists every one of the user's payees on one page, recording the
    criteria it was given rather than applying them.
    """

    def __init__(self, database: FakeDatabase) -> None:
        self.database = database
        self.list_criteria: LookupResourceCriteria[NameSort] | None = None

    def create(self, user_id: UUID, name: str) -> Payee:
        if self.get_by_name(user_id, name) is not None:
            raise NameConflictError
        payee = Payee(id=uuid4(), name=name, archived_at=None)
        self.database.payees[payee.id] = Owned(user_id, payee)
        return payee

    def get(self, user_id: UUID, payee_id: UUID) -> Payee | None:
        owner, payee = self.database.payees.get(payee_id, (None, None))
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
        self.database.payees[payee_id] = Owned(user_id, updated)
        return updated

    def archive(self, user_id: UUID, payee_id: UUID) -> Payee | None:
        payee = self.get(user_id, payee_id)
        if payee is None or payee.archived_at is not None:
            return None
        archived = replace(payee, archived_at=self.database.now)
        self.database.payees[payee_id] = Owned(user_id, archived)
        return archived

    def unarchive(self, user_id: UUID, payee_id: UUID) -> Payee | None:
        payee = self.get(user_id, payee_id)
        if payee is None or payee.archived_at is None:
            return None
        unarchived = replace(payee, archived_at=None)
        self.database.payees[payee_id] = Owned(user_id, unarchived)
        return unarchived

    def delete(self, user_id: UUID, payee_id: UUID) -> bool:
        if self.get(user_id, payee_id) is None:
            return False
        del self.database.payees[payee_id]
        return True

    def list(
        self, user_id: UUID, criteria: LookupResourceCriteria[NameSort]
    ) -> RecordPage[Payee]:
        self.list_criteria = criteria
        payees = [
            payee for owner, payee in self.database.payees.values() if owner == user_id
        ]
        return RecordPage(payees, len(payees))

    def get_by_name(self, user_id: UUID, name: str) -> Payee | None:
        return self.database.find_by_name(self.database.payees, user_id, name)


class FakeTagRepository(TagRepository):
    """Keeps tags in the fake database it's given.

    Refuses a name the user already has, ignoring case, as the database does.
    Lists every one of the user's tags on one page, recording the criteria it
    was given rather than applying them.
    """

    def __init__(self, database: FakeDatabase) -> None:
        self.database = database
        self.list_criteria: LookupResourceCriteria[NameSort] | None = None

    def create(self, user_id: UUID, name: str) -> Tag:
        if self.get_by_name(user_id, name) is not None:
            raise NameConflictError
        tag = Tag(id=uuid4(), name=name)
        self.database.tags[tag.id] = Owned(user_id, tag)
        return tag

    def get(self, user_id: UUID, tag_id: UUID) -> Tag | None:
        owner, tag = self.database.tags.get(tag_id, (None, None))
        return tag if owner == user_id else None

    def update(self, user_id: UUID, tag_id: UUID, name: str) -> Tag | None:
        tag = self.get(user_id, tag_id)
        if tag is None:
            return None
        clash = self.get_by_name(user_id, name)
        if clash is not None and clash.id != tag_id:
            raise NameConflictError
        updated = replace(tag, name=name)
        self.database.tags[tag_id] = Owned(user_id, updated)
        return updated

    def delete(self, user_id: UUID, tag_id: UUID) -> bool:
        if self.get(user_id, tag_id) is None:
            return False
        del self.database.tags[tag_id]
        return True

    def list(
        self, user_id: UUID, criteria: LookupResourceCriteria[NameSort]
    ) -> RecordPage[Tag]:
        self.list_criteria = criteria
        tags = [tag for owner, tag in self.database.tags.values() if owner == user_id]
        return RecordPage(tags, len(tags))

    def get_by_name(self, user_id: UUID, name: str) -> Tag | None:
        return self.database.find_by_name(self.database.tags, user_id, name)


class FakeTransactionCategoryRepository(TransactionCategoryRepository):
    """Keeps transaction categories in the fake database it's given.

    Refuses a name the user already has, ignoring case, and any change to an
    archived category, as the database does. Archives categories at the
    database's ``now``. Lists every one of the user's categories on one page,
    recording the criteria it was given rather than applying them.
    """

    def __init__(self, database: FakeDatabase) -> None:
        self.database = database
        self.list_criteria: TransactionCategoryCriteria | None = None

    def create(
        self, user_id: UUID, name: str, category_type: CategoryType
    ) -> TransactionCategory:
        if self.get_by_name(user_id, name) is not None:
            raise NameConflictError
        category = TransactionCategory(
            id=uuid4(), name=name, type=category_type, archived_at=None
        )
        self.database.transaction_categories[category.id] = Owned(user_id, category)
        return category

    def archive(self, user_id: UUID, category_id: UUID) -> TransactionCategory | None:
        category = self.get(user_id, category_id)
        if category is None or category.archived_at is not None:
            return None
        archived = replace(category, archived_at=self.database.now)
        self.database.transaction_categories[category_id] = Owned(user_id, archived)
        return archived

    def unarchive(self, user_id: UUID, category_id: UUID) -> TransactionCategory | None:
        category = self.get(user_id, category_id)
        if category is None or category.archived_at is None:
            return None
        unarchived = replace(category, archived_at=None)
        self.database.transaction_categories[category_id] = Owned(user_id, unarchived)
        return unarchived

    def delete(self, user_id: UUID, category_id: UUID) -> bool:
        if self.get(user_id, category_id) is None:
            return False
        del self.database.transaction_categories[category_id]
        return True

    def list(
        self, user_id: UUID, criteria: TransactionCategoryCriteria
    ) -> RecordPage[TransactionCategory]:
        self.list_criteria = criteria
        categories = [
            category
            for owner, category in self.database.transaction_categories.values()
            if owner == user_id
        ]
        return RecordPage(categories, len(categories))

    def get(self, user_id: UUID, category_id: UUID) -> TransactionCategory | None:
        owner, category = self.database.transaction_categories.get(
            category_id, (None, None)
        )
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
        self.database.transaction_categories[category_id] = Owned(user_id, updated)
        return updated

    def get_by_name(self, user_id: UUID, name: str) -> TransactionCategory | None:
        return self.database.find_by_name(
            self.database.transaction_categories, user_id, name
        )


class FakeItemCategoryRepository(ItemCategoryRepository):
    """Keeps item categories and their links in the fake database it's given.

    Refuses a name the user already has, ignoring case, as the database does.
    Reads the linked transaction categories from the same database. Refuses
    renaming an archived category, as the database does, and archives
    categories and links at the database's ``now``. Lists every one of the
    user's categories on one page, recording the criteria it was given rather
    than applying them.
    """

    def __init__(self, database: FakeDatabase) -> None:
        self.database = database
        self.list_criteria: ItemCategoryCriteria | None = None

    def create(self, user_id: UUID, name: str) -> ItemCategory:
        if self.get_by_name(user_id, name) is not None:
            raise NameConflictError
        category = ItemCategory(id=uuid4(), name=name, archived_at=None)
        self.database.item_categories[category.id] = Owned(user_id, category)
        return category

    def get(self, user_id: UUID, item_category_id: UUID) -> ItemCategory | None:
        owner, category = self.database.item_categories.get(
            item_category_id, (None, None)
        )
        return category if owner == user_id else None

    def get_by_name(self, user_id: UUID, name: str) -> ItemCategory | None:
        return self.database.find_by_name(self.database.item_categories, user_id, name)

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
        self.database.item_categories[item_category_id] = Owned(user_id, updated)
        return updated

    def archive(
        self, user_id: UUID, item_category_id: UUID
    ) -> tuple[ItemCategory, datetime] | None:
        category = self.get(user_id, item_category_id)
        if category is None or category.archived_at is not None:
            return None
        archived = replace(category, archived_at=self.database.now)
        self.database.item_categories[item_category_id] = Owned(user_id, archived)
        return archived, self.database.now

    def unarchive(
        self, user_id: UUID, item_category_id: UUID
    ) -> tuple[ItemCategory, datetime] | None:
        category = self.get(user_id, item_category_id)
        if category is None or category.archived_at is None:
            return None
        unarchived = replace(category, archived_at=None)
        self.database.item_categories[item_category_id] = Owned(user_id, unarchived)
        return unarchived, category.archived_at

    def delete(self, user_id: UUID, item_category_id: UUID) -> bool:
        if self.get(user_id, item_category_id) is None:
            return False
        del self.database.item_categories[item_category_id]
        return True

    def list(
        self, user_id: UUID, criteria: ItemCategoryCriteria
    ) -> RecordPage[ItemCategory]:
        self.list_criteria = criteria
        categories = [
            category
            for owner, category in self.database.item_categories.values()
            if owner == user_id
        ]
        return RecordPage(categories, len(categories))

    def linked_transaction_categories(
        self, user_id: UUID, item_category_id: UUID
    ) -> tuple[Reference, ...]:
        if self.get(user_id, item_category_id) is None:
            return ()
        categories = self.database.transaction_categories
        linked = (
            categories[link.transaction_category_id].record
            for link, archived_at in self.database.category_links.items()
            if link.item_category_id == item_category_id and archived_at is None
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
        categories = self.database.transaction_categories
        links = self.database.category_links
        for link, archived_at in list(links.items()):
            if (
                link.item_category_id == item_category_id
                and link.transaction_category_id not in wanted
                and archived_at is None
                and categories[link.transaction_category_id].record.archived_at is None
            ):
                links[link] = self.database.now
        for transaction_category_id in wanted:
            links[CategoryLink(item_category_id, transaction_category_id)] = None


class FakeItemRepository(ItemRepository):
    """Keeps items and their sizes in the fake database it's given.

    Archives and unarchives a category's items and their sizes as the database
    does.
    """

    def __init__(self, database: FakeDatabase) -> None:
        self.database = database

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
        items = self.database.items
        sizes = self.database.sizes
        item_ids = {
            item.id
            for owner, item in items.values()
            if owner == user_id
            and item.item_category_id == item_category_id
            and item.archived_at == old
        }
        for item_id, size in sizes.values():
            if item_id in item_ids and size.archived_at == old:
                sizes[size.id] = OwnedByItem(item_id, replace(size, archived_at=new))
        for item_id in item_ids:
            owner, item = items[item_id]
            items[item_id] = Owned(owner, replace(item, archived_at=new))


class FakeUserRepository(UserRepository):
    """Keeps users in the fake database it's given."""

    def __init__(self, database: FakeDatabase) -> None:
        self.database = database

    def get(self, user_id: UUID) -> User | None:
        return self.database.users.get(user_id)

    def create(self, user_id: UUID, name: str) -> bool:
        if user_id in self.database.users:
            return False
        self.database.users[user_id] = User(id=user_id, name=name)
        return True
