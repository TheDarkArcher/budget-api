"""Shared fixtures: Postgres container, migrations, test client and fakes."""

from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from alembic import command
from alembic.config import Config
from constants import BUILD_LABEL
from fakes import (
    FakeDatabase,
    FakeItemCategoryRepository,
    FakeItemRepository,
    FakePayeeRepository,
    FakeTagRepository,
    FakeTransactionCategoryRepository,
)
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from records import (
    World,
    add_item,
    add_item_category,
    add_transaction_category,
    delete_world,
    make_world,
)
from sqlalchemy import Connection, Engine, create_engine, make_url
from sqlalchemy.pool import NullPool
from testcontainers.community.postgres import PostgresContainer

from app.api import v1
from app.core.config import Settings, get_settings
from app.core.dummy_user import DUMMY_USER_ID, DUMMY_USER_NAME
from app.database.engine import get_engine, get_ping_engine
from app.main import create_app
from app.repositories.users import SQLUserRepository

# Pytest only explains failed asserts in test modules and those registered here.
pytest.register_assert_rewrite("problems")

ROOT = Path(__file__).resolve().parents[1]


def clear_caches() -> None:
    """Forget cached settings and engines so they're rebuilt from the env."""
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_ping_engine.cache_clear()


def make_alembic_config(connection: Connection) -> Config:
    """Alembic config that migrates the given connection."""
    config = Config(ROOT / "alembic.ini", toml_file=ROOT / "pyproject.toml")
    config.attributes["connection"] = connection
    return config


@pytest.fixture(scope="session", autouse=True)
def ignore_env_file() -> Iterator[None]:
    # Settings come only from the environment the tests set up.
    with pytest.MonkeyPatch.context() as mp:
        mp.setitem(Settings.model_config, "env_file", None)
        get_settings.cache_clear()
        yield
    get_settings.cache_clear()


@pytest.fixture(scope="session")
def postgres() -> Iterator[PostgresContainer]:
    with PostgresContainer("postgres:18", driver=None) as container:
        yield container


@pytest.fixture(scope="session")
def engine(postgres: PostgresContainer) -> Iterator[Engine]:
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("DATABASE_URL", postgres.get_connection_url())
        clear_caches()
        engine = get_engine()
        with engine.begin() as connection:
            command.upgrade(make_alembic_config(connection), "head")
        yield engine
        engine.dispose()
    clear_caches()


@pytest.fixture
def admin(postgres: PostgresContainer) -> Iterator[Engine]:
    """An engine on the container's default database, for creating databases.

    Each statement commits on its own, as ``CREATE DATABASE`` and ``DROP DATABASE``
    can't run in a transaction.
    """
    url = make_url(postgres.get_connection_url()).set(drivername="postgresql+psycopg")
    engine = create_engine(url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    yield engine
    engine.dispose()


@pytest.fixture
def connection(engine: Engine) -> Iterator[Connection]:
    with engine.connect() as connection:
        transaction = connection.begin()
        yield connection
        transaction.rollback()


@pytest.fixture
def unreachable_database() -> Iterator[None]:
    """Settings whose database nothing listens on, so any connection fails."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("DATABASE_URL", "postgresql://user:secret@127.0.0.1:1/budget")
        get_settings.cache_clear()
        get_ping_engine.cache_clear()
        yield
    get_settings.cache_clear()
    get_ping_engine.cache_clear()


@pytest.fixture
def no_build_label() -> Iterator[None]:
    """Settings with no build label set."""
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv("APP_BUILD", raising=False)
        get_settings.cache_clear()
        yield
    get_settings.cache_clear()


@pytest.fixture
def build_label(no_build_label: None) -> Iterator[str]:
    """Settings whose build label is ``BUILD_LABEL``, which it yields."""
    # Taking no_build_label makes it set up first, so a module that applies
    # no_build_label to every test can't clear the label this fixture sets.
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("APP_BUILD", BUILD_LABEL)
        get_settings.cache_clear()
        yield BUILD_LABEL
    get_settings.cache_clear()


@pytest.fixture
def alembic_config() -> Callable[[Connection], Config]:
    return make_alembic_config


@pytest.fixture
def probe_router(monkeypatch: pytest.MonkeyPatch) -> APIRouter:
    # The real v1 router with a copy of its routes, which monkeypatch swaps
    # back after the test, so probe routes added to it don't leak.
    monkeypatch.setattr(v1.router, "routes", list(v1.router.routes))
    return v1.router


@pytest.fixture
def make_app(connection: Connection) -> Callable[[], FastAPI]:
    # A savepoint for each connection a request opens, so its writes are kept
    # or rolled back as open_connection's transaction does.
    @contextmanager
    def open_savepoint() -> Generator[Connection]:
        with connection.begin_nested():
            yield connection

    # Probe fixtures call this after adding their routes, as the app copies
    # the router's routes when it's built.
    def build() -> FastAPI:
        return create_app(open_connection=open_savepoint)

    return build


@pytest.fixture
def app(make_app: Callable[[], FastAPI]) -> FastAPI:
    return make_app()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def openapi_document(client: TestClient) -> dict[str, Any]:
    """The OpenAPI document the app serves at ``/openapi.json``."""
    document: dict[str, Any] = client.get("/openapi.json").json()
    return document


@pytest.fixture
def dummy_user(connection: Connection) -> UUID:
    SQLUserRepository(connection).create(DUMMY_USER_ID, DUMMY_USER_NAME)
    return DUMMY_USER_ID


@pytest.fixture
def alice(connection: Connection) -> World:
    return make_world(connection, "Alice")


@pytest.fixture
def carol(engine: Engine) -> Iterator[World]:
    """A user with one of each record, committed so other connections see them.

    Deleted with all their records when the test ends, for concurrency tests.
    """
    with engine.connect() as setup:
        world = make_world(setup, "Carol")
        setup.commit()
    yield world
    with engine.connect() as cleanup:
        delete_world(cleanup, world)
        cleanup.commit()


@pytest.fixture
def groceries(connection: Connection, dummy_user: UUID) -> UUID:
    return add_transaction_category(connection, dummy_user, "Groceries")


@pytest.fixture
def drinks(connection: Connection, dummy_user: UUID) -> UUID:
    return add_item_category(connection, dummy_user, "Drinks")


@pytest.fixture
def snacks(connection: Connection, dummy_user: UUID) -> UUID:
    return add_item_category(connection, dummy_user, "Snacks")


@pytest.fixture
def milk(connection: Connection, drinks: UUID, dummy_user: UUID) -> UUID:
    return add_item(connection, dummy_user, drinks, "Milk")


@pytest.fixture
def fake_database() -> FakeDatabase:
    return FakeDatabase()


@pytest.fixture
def fake_item_category_repo(fake_database: FakeDatabase) -> FakeItemCategoryRepository:
    return FakeItemCategoryRepository(fake_database)


@pytest.fixture
def fake_item_repo(fake_database: FakeDatabase) -> FakeItemRepository:
    return FakeItemRepository(fake_database)


@pytest.fixture
def fake_payee_repo(fake_database: FakeDatabase) -> FakePayeeRepository:
    return FakePayeeRepository(fake_database)


@pytest.fixture
def fake_tag_repo(fake_database: FakeDatabase) -> FakeTagRepository:
    return FakeTagRepository(fake_database)


@pytest.fixture
def fake_transaction_category_repo(
    fake_database: FakeDatabase,
) -> FakeTransactionCategoryRepository:
    return FakeTransactionCategoryRepository(fake_database)
