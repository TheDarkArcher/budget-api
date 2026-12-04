"""Dependencies shared by the API's endpoints."""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import Connection

from app.api.idempotency import IdempotencyKeyHeader, IdempotentCreate
from app.database.engine import ConnectionOpener
from app.domain.users import User
from app.repositories.idempotency_keys import SQLIdempotencyKeyRepository
from app.repositories.item_categories import (
    ItemCategoryRepository,
    SQLItemCategoryRepository,
)
from app.repositories.items import ItemRepository, SQLItemRepository
from app.repositories.payees import PayeeRepository, SQLPayeeRepository
from app.repositories.tags import SQLTagRepository, TagRepository
from app.repositories.transaction_categories import (
    SQLTransactionCategoryRepository,
    TransactionCategoryRepository,
)
from app.repositories.users import SQLUserRepository, UserRepository


def get_connection(request: Request) -> Iterator[Connection]:
    """Provide the request's connection, in a transaction for the endpoint's work.

    The transaction commits when the endpoint returns, before the response
    starts, so a failed commit gives a 500 rather than a success. It rolls
    back if the endpoint raises, so a failed request keeps none of its writes.

    Args:
        request: The request being handled.

    Yields:
        The request's database connection.
    """
    open_connection: ConnectionOpener = request.app.state.open_connection
    with open_connection() as connection:
        yield connection


ConnectionDep = Annotated[Connection, Depends(get_connection, scope="function")]


def get_user_repository(connection: ConnectionDep) -> UserRepository:
    """Provide the user repository for one request.

    Args:
        connection: The request's database connection.

    Returns:
        A user repository on that connection.
    """
    return SQLUserRepository(connection)


UserRepositoryDep = Annotated[UserRepository, Depends(get_user_repository)]


def get_item_category_repository(connection: ConnectionDep) -> ItemCategoryRepository:
    """Provide the item category repository for one request.

    Args:
        connection: The request's database connection.

    Returns:
        An item category repository on that connection.
    """
    return SQLItemCategoryRepository(connection)


ItemCategoryRepositoryDep = Annotated[
    ItemCategoryRepository, Depends(get_item_category_repository)
]


def get_item_repository(connection: ConnectionDep) -> ItemRepository:
    """Provide the item repository for one request.

    Args:
        connection: The request's database connection.

    Returns:
        An item repository on that connection.
    """
    return SQLItemRepository(connection)


ItemRepositoryDep = Annotated[ItemRepository, Depends(get_item_repository)]


def get_payee_repository(connection: ConnectionDep) -> PayeeRepository:
    """Provide the payee repository for one request.

    Args:
        connection: The request's database connection.

    Returns:
        A payee repository on that connection.
    """
    return SQLPayeeRepository(connection)


PayeeRepositoryDep = Annotated[PayeeRepository, Depends(get_payee_repository)]


def get_tag_repository(connection: ConnectionDep) -> TagRepository:
    """Provide the tag repository for one request.

    Args:
        connection: The request's database connection.

    Returns:
        A tag repository on that connection.
    """
    return SQLTagRepository(connection)


TagRepositoryDep = Annotated[TagRepository, Depends(get_tag_repository)]


def get_transaction_category_repository(
    connection: ConnectionDep,
) -> TransactionCategoryRepository:
    """Provide the transaction category repository for one request.

    Args:
        connection: The request's database connection.

    Returns:
        A transaction category repository on that connection.
    """
    return SQLTransactionCategoryRepository(connection)


TransactionCategoryRepositoryDep = Annotated[
    TransactionCategoryRepository, Depends(get_transaction_category_repository)
]


def get_current_user(request: Request) -> User:
    """Provide the user the current-user resolver found for the request.

    Args:
        request: The request, after the current-user resolver has run.

    Returns:
        The current user.
    """
    user: User = request.state.user
    return user


CurrentUserDep = Annotated[User, Depends(get_current_user)]


def get_idempotent_create(
    request: Request,
    connection: ConnectionDep,
    user: CurrentUserDep,
    key: IdempotencyKeyHeader = None,
) -> IdempotentCreate:
    """Provide the current user's create request, with its key if it has one.

    Args:
        request: The request, after the current-user resolver has run.
        connection: The request's database connection.
        user: The current user.
        key: The request's ``Idempotency-Key`` header.

    Returns:
        The create request.
    """
    return IdempotentCreate(
        SQLIdempotencyKeyRepository(connection),
        user.id,
        request.method,
        request.scope["path"],
        key,
    )


IdempotentCreateDep = Annotated[IdempotentCreate, Depends(get_idempotent_create)]
