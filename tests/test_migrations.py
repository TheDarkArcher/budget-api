"""Tests for the Alembic migrations."""

from collections.abc import Callable, Iterator

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sql import rows, run
from sqlalchemy import Connection, Engine, create_engine, tstring
from sqlalchemy.pool import NullPool

# Everything a migration can create in the public schema, apart from Alembic's
# own table. Indexes, constraints and triggers go with their tables.
SCHEMA_OBJECTS = tstring(t"""
    SELECT 'relation ' || relname FROM pg_class
    WHERE relnamespace = 'public'::regnamespace
        AND relkind IN ('r', 'p', 'v', 'm', 'S', 'f', 'c')
        AND relname != 'alembic_version'
    UNION ALL
    SELECT 'type ' || typname FROM pg_type
    WHERE typnamespace = 'public'::regnamespace AND typtype IN ('e', 'd', 'r', 'm')
    UNION ALL
    SELECT 'function ' || proname FROM pg_proc
    WHERE pronamespace = 'public'::regnamespace
""")


def migration_version(connection: Connection) -> str | None:
    """Return the migration the database is at, or ``None`` at base."""
    # No helper in sql allows an empty result, which base gives.
    version: str | None = connection.execute(
        tstring(t"SELECT version_num FROM alembic_version")
    ).scalar_one_or_none()
    return version


@pytest.fixture
def scratch_engine(admin: Engine) -> Iterator[Engine]:
    with admin.connect() as connection:
        run(connection, tstring(t"CREATE DATABASE round_trip"))
    engine = create_engine(admin.url.set(database="round_trip"), poolclass=NullPool)
    yield engine
    engine.dispose()
    with admin.connect() as connection:
        run(connection, tstring(t"DROP DATABASE round_trip WITH (FORCE)"))


def test_round_trip(
    scratch_engine: Engine, alembic_config: Callable[[Connection], Config]
) -> None:
    """DESIGN.md Testing (pytest): the migration round-trip test, an upgrade to head, a
    downgrade to base, then another upgrade.
    """
    with scratch_engine.begin() as connection:
        config = alembic_config(connection)
        expected_head = ScriptDirectory.from_config(config).get_current_head()

        command.upgrade(config, "head")
        assert migration_version(connection) == expected_head
        assert rows(connection, SCHEMA_OBJECTS)
        command.downgrade(config, "base")
        assert migration_version(connection) is None
        assert rows(connection, SCHEMA_OBJECTS) == set()
        command.upgrade(config, "head")
        assert migration_version(connection) == expected_head
