"""SQL helpers shared by tests that read and write the database directly."""

import time
from datetime import datetime
from typing import Any

import pytest
from sqlalchemy import Connection, Row, TString, text, tstring


def one(connection: Connection, sql: TString) -> Any:
    """Run a query that returns exactly one value, and return it."""
    return connection.execute(sql).scalar_one()


def one_row(connection: Connection, sql: TString) -> Row[*tuple[Any, ...]]:
    """Run a query that returns exactly one row, and return it."""
    return connection.execute(sql).one()


def count(connection: Connection, sql: TString) -> int:
    """Run a ``SELECT count(*)`` query and return the count."""
    result: int = one(connection, sql)
    return result


def rows(connection: Connection, sql: TString) -> set[tuple[Any, ...]]:
    """Run a query and return its rows as a set of tuples, ignoring order."""
    return {tuple(row) for row in connection.execute(sql)}


def ordered_rows(connection: Connection, sql: TString) -> list[tuple[Any, ...]]:
    """Run a query and return its rows as a list of tuples, in the query's order."""
    return [tuple(row) for row in connection.execute(sql)]


def transaction_time(connection: Connection) -> datetime:
    """Return the start time of the test's transaction, which ``now()`` gives.

    Requests run in the test's transaction, so this is also the time a request
    archives a record at.
    """
    start: datetime = one(connection, tstring(t"SELECT now()"))
    return start


def wait_until_blocked(connection: Connection, query: str) -> None:
    """Wait until a statement matching a ``LIKE`` pattern is blocked by a lock.

    Fails the test if none is within 10 seconds.
    """
    # Statistics are read once per transaction, so each check ends its own.
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        blocked = one(
            connection,
            tstring(t"""
                SELECT EXISTS (
                    SELECT FROM pg_stat_activity
                    WHERE datname = current_database()
                        AND wait_event_type = 'Lock'
                        AND query LIKE {query}
                )
            """),
        )
        connection.rollback()
        if blocked:
            return
        time.sleep(0.05)
    pytest.fail(f"no statement like {query!r} was blocked")


def run(connection: Connection, sql: TString) -> None:
    """Run a statement whose result isn't needed."""
    connection.execute(sql)


def bound_tstring(raw_sql: str, **params: object) -> TString:
    """Turn SQL with ``:name`` parameters into a t-string that binds the values.

    Args:
        raw_sql: SQL with ``:name`` bound parameters.
        **params: Values for the parameters. Any the SQL doesn't use are ignored.

    Returns:
        A t-string that runs the SQL with the values bound.
    """
    sql = text(raw_sql)
    params = {k: v for k, v in params.items() if k in sql._bindparams}
    return tstring(t"{sql.bindparams(**params)}")
