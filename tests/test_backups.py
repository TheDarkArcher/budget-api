"""Tests for the backup and restore script, against a real PostgreSQL.

They run ``pg_dump`` and ``pg_restore`` in the tests' own Postgres container,
on scratch databases, so they never touch the database other tests use.
"""

import logging
import re
import stat
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from sql import one, run
from sqlalchemy import Engine, TString, create_engine, tstring
from sqlalchemy.pool import NullPool
from testcontainers.community.postgres import PostgresContainer

import backups
from backups import (
    DatabaseCommandError,
    RestoreError,
    backup,
    main,
    restore,
)

# ============================
# |   Helpers and fixtures   |
# ============================


DATABASE = "backup_scratch"
OLD_ASIDE = f"{DATABASE}_before_restore_20000101T000000"
# The time tests fix the script's timestamp to, and the set-aside name it gives.
TIMESTAMP = "20261111T143000"
NEW_ASIDE = f"{DATABASE}_before_restore_{TIMESTAMP}"
# Every scratch database these tests create starts with DATABASE.
SCRATCH_DATABASES = r"backup\_scratch%"
# What the error names when putting the original database back fails.
SET_ASIDE_MESSAGE = f'safe in the database "{NEW_ASIDE}"'
# A command the script can't start, as one of the ways a step can fail.
OS_ERROR = pytest.param(PermissionError("can't start the command"), id="os error")
# Ways dropping the set-aside copy can fail.
CLEAN_UP_ERRORS = [
    pytest.param(DatabaseCommandError("drop failed"), id="database error"),
    OS_ERROR,
]
# A restore command, for tests that interrupt main.
RESTORE_COMMAND = ["restore", "backups/any.dump"]
# The commands main runs, for tests of interrupting them.
INTERRUPTED_COMMANDS = [
    pytest.param(["backup"], id="backup"),
    pytest.param(RESTORE_COMMAND, id="restore"),
]


def dump_database_name(path: Path) -> str:
    with path.open("rb") as dump:
        return backups._read_database_name(dump, path)


def notes(engine: Engine) -> list[str]:
    with engine.connect() as connection:
        return list(
            connection.execute(
                tstring(t"SELECT name FROM notes ORDER BY name")
            ).scalars()
        )


def add_note(engine: Engine, name: str) -> None:
    with engine.begin() as connection:
        run(connection, tstring(t"INSERT INTO notes (name) VALUES ({name})"))


def scratch_databases(admin: Engine) -> list[str]:
    with admin.connect() as connection:
        return list(
            connection.execute(
                tstring(t"""
                    SELECT datname
                    FROM pg_database
                    WHERE datname LIKE {SCRATCH_DATABASES}
                    ORDER BY datname
                """)
            ).scalars()
        )


def container_command(
    postgres: PostgresContainer, database: str = DATABASE
) -> tuple[str, ...]:
    # Runs a command in the tests' Postgres container, which sees `database`
    # as its POSTGRES_DB, so a backup dumps that database.
    container_id = postgres.get_wrapped_container().id
    # docker's untyped id could be None as far as type checkers can tell, but
    # a started container always has one.
    assert container_id is not None
    return (
        "docker",
        "exec",
        "-i",
        "-e",
        f"POSTGRES_DB={database}",
        container_id,
    )


def interrupt(*args: object, **kwargs: object) -> str:
    raise KeyboardInterrupt


def fail_psql(
    monkeypatch: pytest.MonkeyPatch, prefix: str, error: BaseException
) -> None:
    # Runs psql for real, except a statement starting with `prefix`, which
    # raises `error` instead.
    real_psql = backups._psql

    def failing_psql(sql: str, **variables: str) -> str:
        if sql.startswith(prefix):
            raise error
        return real_psql(sql, **variables)

    monkeypatch.setattr(backups, "_psql", failing_psql)


def drop_scratch(admin: Engine) -> None:
    with admin.connect() as connection:
        run(connection, tstring(t"DROP DATABASE backup_scratch"))


def make_restores_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    # Runs every command for real, then reports `pg_restore --create` as
    # failed, after it has already created and filled the new database. The
    # wrapper finds the container's script among its arguments.
    monkeypatch.setattr(
        backups,
        "COMPOSE_DB",
        (
            "sh",
            "-c",
            '"$@"; status=$?; for arg; do case "$arg" in "pg_restore --create"*) '
            'echo "restore failed" >&2; exit 1;; esac; done; exit $status',
            "wrapper",
            *backups.COMPOSE_DB,
        ),
    )


def interrupted_after_restore(real_run: Callable[..., str]) -> Callable[..., str]:
    # Runs every command for real, then raises KeyboardInterrupt, as Ctrl-C
    # would, once `pg_restore --create` has created and filled the database.
    def run(script: str, *args: str, **kwargs: Any) -> str:
        output = real_run(script, *args, **kwargs)
        if script.startswith("pg_restore --create"):
            raise KeyboardInterrupt
        return output

    return run


def record_psql(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, str]]]:
    # Runs psql for real and records each statement with its variables, so a
    # test can see whether the existing database was renamed aside or dropped,
    # and under what name.
    calls: list[tuple[str, dict[str, str]]] = []
    real_psql = backups._psql

    def recording_psql(sql: str, **variables: str) -> str:
        calls.append((sql, variables))
        return real_psql(sql, **variables)

    monkeypatch.setattr(backups, "_psql", recording_psql)
    return calls


def restore_argv(dump: Path, *, force: bool = False) -> list[str]:
    """Return main's arguments for restoring the dump, with ``--force`` if asked."""
    return ["restore", str(dump), *(["--force"] if force else [])]


def make_empty(scratch: Engine) -> None:
    # Leaves the scratch database as empty as a newly created one.
    with scratch.begin() as connection:
        run(connection, tstring(t"DROP TABLE notes"))


def database_oid(admin: Engine) -> int:
    # Changes whenever the scratch database is dropped and created again.
    with admin.connect() as connection:
        oid: int = one(
            connection,
            tstring(t"SELECT oid FROM pg_database WHERE datname = {DATABASE}"),
        )
    return oid


@pytest.fixture(autouse=True)
def use_test_container(
    postgres: PostgresContainer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Points the script at the tests' container, and its dumps at a
    # temporary folder.
    monkeypatch.setattr(backups, "COMPOSE_DB", container_command(postgres))
    monkeypatch.setattr(backups, "BACKUPS_DIR", tmp_path / "backups")


@pytest.fixture
def missing_dump(tmp_path: Path) -> Path:
    """A dump path that holds no file."""
    return tmp_path / "missing.dump"


@pytest.fixture
def scratch(admin: Engine) -> Iterator[Engine]:
    engine = create_engine(admin.url.set(database=DATABASE), poolclass=NullPool)
    try:
        with admin.connect() as connection:
            run(connection, tstring(t"CREATE DATABASE backup_scratch"))
        with engine.begin() as connection:
            run(connection, tstring(t"CREATE TABLE notes (name text NOT NULL)"))
        add_note(engine, "original")
        yield engine
    finally:
        engine.dispose()
        # Drops every scratch database, including set-aside copies, whatever
        # state a test left them in. It goes through the admin connection
        # rather than the script, so a test's patches can't get in the way.
        with admin.connect() as connection:
            drops = (
                connection.execute(
                    tstring(t"""
                        SELECT format('DROP DATABASE %I WITH (FORCE)', datname)
                        FROM pg_database
                        WHERE datname LIKE {SCRATCH_DATABASES}
                    """)
                )
                .scalars()
                .all()
            )
            for drop in drops:
                connection.exec_driver_sql(drop)


@pytest.fixture
def dump(scratch: Engine) -> Path:
    return backup()


# ==================
# |   Backing up   |
# ==================


def test_backup_writes_a_timestamped_dump_of_the_database(
    dump: Path,
) -> None:
    """DESIGN.md Backups: uv run poe backup runs pg_dump -Fc and writes
    backups/db_backup_<timestamp>.dump, in ISO 8601 basic format.
    """
    assert dump.parent == backups.BACKUPS_DIR
    assert re.fullmatch(r"db_backup_\d{8}T\d{6}\.dump", dump.name)
    assert dump_database_name(dump) == DATABASE


def test_backup_is_readable_only_by_its_owner(dump: Path) -> None:
    """DESIGN.md Backups: a dump is readable only by its owner."""
    assert stat.S_IMODE(dump.stat().st_mode) == 0o600


@pytest.mark.usefixtures("scratch")
def test_backup_creates_the_folder() -> None:
    """DESIGN.md Backups: a backup creates the backups/ folder if it's missing."""
    assert not backups.BACKUPS_DIR.exists()
    assert backup().parent == backups.BACKUPS_DIR


def test_a_failed_backup_leaves_no_file(
    postgres: PostgresContainer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DESIGN.md Backups: a backup that fails leaves no file."""
    monkeypatch.setattr(
        backups, "COMPOSE_DB", container_command(postgres, "no_such_database")
    )
    with pytest.raises(DatabaseCommandError):
        backup()
    assert list(backups.BACKUPS_DIR.iterdir()) == []


def test_an_interrupted_backup_leaves_no_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DESIGN.md Backups: a backup that is interrupted leaves no file."""
    monkeypatch.setattr(backups, "_run", interrupt)
    with pytest.raises(KeyboardInterrupt):
        backup()
    assert list(backups.BACKUPS_DIR.iterdir()) == []


@pytest.mark.usefixtures("scratch")
def test_a_second_backup_in_the_same_second_keeps_the_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DESIGN.md Backups: a backup never overwrites an existing dump."""
    monkeypatch.setattr(backups, "_timestamp", lambda: TIMESTAMP)
    first = backup()
    expected_size = first.stat().st_size
    with pytest.raises(FileExistsError):
        backup()
    assert first.stat().st_size == expected_size > 0


# =======================
# |   Emptiness check   |
# =======================


def test_a_new_database_counts_as_empty(scratch: Engine) -> None:
    """DESIGN.md Backups: a database counts as empty when it has no schemas besides
    public and PostgreSQL's built-in ones, nothing in public and no large objects.
    """
    make_empty(scratch)
    assert backups._is_empty(DATABASE)


# Each case leaves one object in the otherwise empty scratch database.
@pytest.mark.parametrize(
    "sql",
    [
        pytest.param(tstring(t"CREATE TABLE things (id int)"), id="table"),
        pytest.param(tstring(t"CREATE VIEW one AS SELECT 1 AS one"), id="view"),
        pytest.param(tstring(t"CREATE SEQUENCE counter"), id="sequence"),
        pytest.param(
            tstring(t"CREATE FUNCTION one() RETURNS int LANGUAGE sql AS 'SELECT 1'"),
            id="function",
        ),
        pytest.param(tstring(t"CREATE TYPE mood AS ENUM ('happy')"), id="type"),
        pytest.param(tstring(t"CREATE SCHEMA extra"), id="schema"),
        pytest.param(tstring(t"CREATE EXTENSION pg_trgm"), id="extension"),
        pytest.param(tstring(t"SELECT lo_create(0)"), id="large object"),
    ],
)
def test_any_object_counts_as_not_empty(scratch: Engine, sql: TString) -> None:
    """DESIGN.md Backups: a database counts as empty when it has no schemas besides
    public and PostgreSQL's built-in ones, nothing in public and no large objects.
    """
    make_empty(scratch)
    with scratch.begin() as connection:
        run(connection, sql)
    assert not backups._is_empty(DATABASE)


def test_a_database_that_cant_be_checked_counts_as_not_empty() -> None:
    """DESIGN.md Backups: a database whose emptiness can't be checked counts as not
    empty.
    """
    assert not backups._is_empty("no_such_database")


def test_a_database_that_cant_be_checked_is_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """DESIGN.md Backups: a warning is logged when a database's emptiness can't be
    checked.
    """
    with caplog.at_level(logging.WARNING):
        backups._is_empty("no_such_database")
    assert 'Couldn\'t check whether "no_such_database" is empty' in caplog.text


# =========================================
# |   Restoring into a missing database   |
# =========================================


def test_restores_into_a_missing_database(
    dump: Path, scratch: Engine, admin: Engine
) -> None:
    """DESIGN.md Backups: a missing database is created for the restore."""
    drop_scratch(admin)
    restore(dump)
    assert notes(scratch) == ["original"]
    assert scratch_databases(admin) == [DATABASE]


def test_a_failed_restore_into_a_missing_database_leaves_nothing(
    dump: Path, admin: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DESIGN.md Backups: nothing is left behind if a restore into a missing database
    fails.
    """
    drop_scratch(admin)
    make_restores_fail(monkeypatch)
    with pytest.raises(RestoreError, match="nothing was changed"):
        restore(dump)
    assert scratch_databases(admin) == []


def test_an_interrupted_restore_into_a_missing_database_leaves_nothing(
    dump: Path,
    admin: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DESIGN.md Backups: nothing is left behind if a restore into a missing database is
    interrupted.
    """
    drop_scratch(admin)
    monkeypatch.setattr(backups, "_run", interrupted_after_restore(backups._run))
    with pytest.raises(KeyboardInterrupt):
        restore(dump)
    assert scratch_databases(admin) == []


# ========================================
# |   Restoring over an empty database   |
# ========================================


def test_restores_over_an_empty_database(
    dump: Path, scratch: Engine, admin: Engine
) -> None:
    """DESIGN.md Backups: uv run poe restore <file> loads the named dump into the
    database.
    """
    make_empty(scratch)
    restore(dump)
    assert notes(scratch) == ["original"]
    assert scratch_databases(admin) == [DATABASE]


def test_drops_an_empty_database_rather_than_setting_it_aside(
    dump: Path, scratch: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DESIGN.md Backups: an existing empty database is dropped rather than set
    aside.
    """
    make_empty(scratch)
    calls = record_psql(monkeypatch)
    restore(dump)
    expected_call = ('DROP DATABASE :"database";', {"database": DATABASE})
    assert not any("RENAME" in sql for sql, _ in calls)
    assert expected_call in calls


def test_a_failed_restore_over_an_empty_database_leaves_it_empty(
    dump: Path, scratch: Engine, admin: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DESIGN.md Backups: an empty database is recreated empty if the restore fails."""
    make_empty(scratch)
    earlier_oid = database_oid(admin)
    make_restores_fail(monkeypatch)
    with pytest.raises(RestoreError, match="nothing was changed"):
        restore(dump)
    assert scratch_databases(admin) == [DATABASE]
    # Dropped and created again, empty.
    assert database_oid(admin) != earlier_oid
    assert backups._is_empty(DATABASE)


def test_a_failed_drop_of_an_empty_database_changes_nothing(
    dump: Path,
    scratch: Engine,
    admin: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DESIGN.md Backups: if dropping an empty database fails, the restore stops without
    changing anything.
    """
    make_empty(scratch)
    expected_oid = database_oid(admin)
    fail_psql(
        monkeypatch, 'DROP DATABASE :"database";', DatabaseCommandError("drop failed")
    )
    with pytest.raises(RestoreError, match="Couldn't replace the empty database"):
        restore(dump)
    assert database_oid(admin) == expected_oid


def test_a_failed_recreate_says_no_data_was_lost(
    dump: Path,
    scratch: Engine,
    admin: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DESIGN.md Backups: if recreating an empty database fails, the error says no data
    was lost.
    """
    make_empty(scratch)
    fail_psql(monkeypatch, "CREATE DATABASE", DatabaseCommandError("create failed"))
    make_restores_fail(monkeypatch)
    with pytest.raises(RestoreError, match="was empty, so no data was lost"):
        restore(dump)
    assert scratch_databases(admin) == []


def test_an_interrupted_restore_over_an_empty_database_leaves_it_empty(
    dump: Path,
    scratch: Engine,
    admin: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DESIGN.md Backups: an interrupted restore is undone the same way as a failed
    one.
    """
    make_empty(scratch)
    earlier_oid = database_oid(admin)
    monkeypatch.setattr(backups, "_run", interrupted_after_restore(backups._run))
    with pytest.raises(KeyboardInterrupt):
        restore(dump)
    assert scratch_databases(admin) == [DATABASE]
    assert database_oid(admin) != earlier_oid
    assert backups._is_empty(DATABASE)


def test_an_empty_database_with_a_long_name_isnt_refused(
    dump: Path,
    scratch: Engine,
    admin: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DESIGN.md Backups: a database whose set-aside name would be too long isn't
    refused when it is empty, because it is dropped rather than set aside.
    """
    # Only a database that's set aside needs a name short enough for that.
    make_empty(scratch)
    monkeypatch.setattr(backups, "_timestamp", lambda: "x" * 40)
    restore(dump)
    assert notes(scratch) == ["original"]
    assert scratch_databases(admin) == [DATABASE]


# ===========================================
# |   Restoring over a database with data   |
# ===========================================


def test_refuses_a_database_with_data_without_force(
    dump: Path, scratch: Engine, admin: Engine
) -> None:
    """DESIGN.md Backups: restore refuses to overwrite an existing database that isn't
    empty unless -f or --force is given.
    """
    add_note(scratch, "changed")
    with pytest.raises(RestoreError, match="--force"):
        restore(dump)
    assert notes(scratch) == ["changed", "original"]
    assert scratch_databases(admin) == [DATABASE]


def test_force_replaces_the_database(
    dump: Path, scratch: Engine, admin: Engine
) -> None:
    """DESIGN.md Backups: restore overwrites an existing database that isn't empty when
    -f or --force is given.
    """
    add_note(scratch, "changed")
    restore(dump, force=True)
    assert notes(scratch) == ["original"]
    assert scratch_databases(admin) == [DATABASE]


def test_refuses_a_database_that_is_in_use(
    dump: Path, scratch: Engine, admin: Engine
) -> None:
    """DESIGN.md Backups: a restore refuses while anything is connected to the
    database.
    """
    add_note(scratch, "changed")
    with scratch.connect(), pytest.raises(RestoreError, match="stop the app"):
        restore(dump, force=True)
    assert notes(scratch) == ["changed", "original"]
    assert scratch_databases(admin) == [DATABASE]


@pytest.mark.usefixtures("scratch")
def test_sets_the_database_aside_under_a_timestamped_name(
    dump: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DESIGN.md Backups: a set-aside copy is named
    <name>_before_restore_<timestamp>.
    """
    monkeypatch.setattr(backups, "_timestamp", lambda: TIMESTAMP)
    calls = record_psql(monkeypatch)
    restore(dump, force=True)
    expected_call = (
        'ALTER DATABASE :"database" RENAME TO :"aside";',
        {"database": DATABASE, "aside": NEW_ASIDE},
    )
    assert expected_call in calls


@pytest.mark.usefixtures("scratch")
def test_a_copy_left_by_an_earlier_restore_is_left_alone(
    dump: Path, admin: Engine
) -> None:
    """DESIGN.md Backups: a set-aside copy left by an earlier restore doesn't block a
    later restore and is left unchanged.
    """
    with admin.connect() as connection:
        # A database name can't be a bound parameter, so PostgreSQL builds the
        # statement.
        create = one(
            connection, tstring(t"SELECT format('CREATE DATABASE %I', {OLD_ASIDE})")
        )
        connection.exec_driver_sql(create)
    restore(dump, force=True)
    assert scratch_databases(admin) == [DATABASE, OLD_ASIDE]


def test_a_failed_restore_keeps_the_original_database(
    dump: Path, scratch: Engine, admin: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DESIGN.md Backups: a set-aside database is put back if the restore fails."""
    add_note(scratch, "changed")
    make_restores_fail(monkeypatch)
    with pytest.raises(RestoreError, match="nothing was changed"):
        restore(dump, force=True)
    assert notes(scratch) == ["changed", "original"]
    assert scratch_databases(admin) == [DATABASE]


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(DatabaseCommandError("rename failed"), id="database error"),
        OS_ERROR,
    ],
)
def test_a_failed_undo_says_where_the_original_data_is(
    dump: Path,
    admin: Engine,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
) -> None:
    """DESIGN.md Backups: if putting the original database back fails, the error names
    the database that holds it.
    """
    monkeypatch.setattr(backups, "_timestamp", lambda: TIMESTAMP)
    fail_psql(monkeypatch, 'ALTER DATABASE :"aside"', error)
    make_restores_fail(monkeypatch)
    with pytest.raises(RestoreError, match=SET_ASIDE_MESSAGE):
        restore(dump, force=True)
    assert scratch_databases(admin) == [NEW_ASIDE]


def test_refuses_a_name_too_long_to_set_aside(
    dump: Path,
    scratch: Engine,
    admin: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DESIGN.md Backups: a database whose set-aside name would be too long for
    PostgreSQL is refused.
    """
    # A timestamp long enough to push the set-aside name past 63 bytes.
    monkeypatch.setattr(backups, "_timestamp", lambda: "x" * 40)
    add_note(scratch, "changed")
    with pytest.raises(RestoreError, match="too long"):
        restore(dump, force=True)
    assert notes(scratch) == ["changed", "original"]
    assert scratch_databases(admin) == [DATABASE]


def test_an_interrupted_restore_puts_the_original_back(
    dump: Path,
    scratch: Engine,
    admin: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DESIGN.md Backups: an interrupted restore is undone the same way as a failed
    one.
    """
    monkeypatch.setattr(backups, "_run", interrupted_after_restore(backups._run))
    add_note(scratch, "changed")
    with pytest.raises(KeyboardInterrupt):
        restore(dump, force=True)
    assert notes(scratch) == ["changed", "original"]
    assert scratch_databases(admin) == [DATABASE]


def test_an_interrupted_restore_reports_a_failed_undo(
    dump: Path,
    admin: Engine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """DESIGN.md Backups: if putting the original database back fails, the error names
    the database that holds it.
    """
    monkeypatch.setattr(backups, "_timestamp", lambda: TIMESTAMP)
    monkeypatch.setattr(backups, "_run", interrupted_after_restore(backups._run))
    fail_psql(
        monkeypatch, 'ALTER DATABASE :"aside"', DatabaseCommandError("rename failed")
    )
    with pytest.raises(KeyboardInterrupt):
        restore(dump, force=True)
    assert SET_ASIDE_MESSAGE in caplog.text
    assert scratch_databases(admin) == [NEW_ASIDE]


@pytest.mark.parametrize("error", CLEAN_UP_ERRORS)
def test_a_failed_clean_up_still_counts_as_restored(
    dump: Path, scratch: Engine, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    """DESIGN.md Backups: if dropping the set-aside copy fails after a successful
    restore, the restore still succeeds.
    """
    fail_psql(monkeypatch, 'DROP DATABASE :"aside"', error)
    add_note(scratch, "changed")
    restore(dump, force=True)
    assert notes(scratch) == ["original"]


@pytest.mark.parametrize("error", CLEAN_UP_ERRORS)
def test_a_failed_clean_up_leaves_the_set_aside_copy(
    dump: Path,
    scratch: Engine,
    admin: Engine,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
) -> None:
    """DESIGN.md Backups: if dropping the set-aside copy fails after a successful
    restore, the copy is left in place.
    """
    monkeypatch.setattr(backups, "_timestamp", lambda: TIMESTAMP)
    fail_psql(monkeypatch, 'DROP DATABASE :"aside"', error)
    add_note(scratch, "changed")
    restore(dump, force=True)
    assert scratch_databases(admin) == [DATABASE, NEW_ASIDE]


@pytest.mark.parametrize("error", CLEAN_UP_ERRORS)
def test_a_failed_clean_up_is_logged(
    dump: Path,
    scratch: Engine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
) -> None:
    """DESIGN.md Backups: if dropping the set-aside copy fails after a successful
    restore, the restore logs a warning.
    """
    fail_psql(monkeypatch, 'DROP DATABASE :"aside"', error)
    add_note(scratch, "changed")
    restore(dump, force=True)
    assert "couldn't drop the set-aside copy" in caplog.text


# ================================
# |   Dumps that can't be read   |
# ================================


def test_a_dump_that_cant_be_opened_changes_nothing(
    scratch: Engine, admin: Engine, missing_dump: Path
) -> None:
    """DESIGN.md Backups: a file that can't be opened is refused without changing
    anything.
    """
    add_note(scratch, "changed")
    with pytest.raises(RestoreError, match=r"Couldn't open .*nothing was changed"):
        restore(missing_dump, force=True)
    assert notes(scratch) == ["changed", "original"]
    assert scratch_databases(admin) == [DATABASE]


def test_rejects_a_file_that_isnt_a_dump(tmp_path: Path) -> None:
    """DESIGN.md Backups: a file that isn't a dump is refused without changing
    anything.
    """
    path = tmp_path / "notes.txt"
    path.write_text("not a dump")
    with pytest.raises(RestoreError, match="Couldn't read"):
        restore(path)


# ====================
# |   Command line   |
# ====================


@pytest.mark.usefixtures("scratch")
def test_main_backs_up_the_database() -> None:
    """DESIGN.md Tooling (Engineering Practice): backup dumps the database to a
    timestamped file.
    """
    main(["backup"])
    (dump,) = backups.BACKUPS_DIR.glob("db_backup_*.dump")
    assert dump_database_name(dump) == DATABASE


def test_main_restores_a_chosen_dump(dump: Path, scratch: Engine) -> None:
    """DESIGN.md Tooling (Engineering Practice): restore loads a chosen dump back into
    the database.
    """
    add_note(scratch, "changed")
    main(restore_argv(dump, force=True))
    assert notes(scratch) == ["original"]


@pytest.mark.usefixtures("scratch")
def test_main_exits_with_success_after_backing_up_and_restoring() -> None:
    """DESIGN.md Backups: backup and restore exit with 0 on success."""
    backup_exit = main(["backup"])
    (dump,) = backups.BACKUPS_DIR.glob("db_backup_*.dump")
    restore_exit = main(restore_argv(dump, force=True))
    assert (backup_exit, restore_exit) == (0, 0)


def test_main_reports_a_missing_file(
    missing_dump: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """DESIGN.md Backups: a file that can't be opened is refused."""
    caplog.set_level(logging.ERROR)
    main(restore_argv(missing_dump))
    assert "missing.dump" in caplog.text


def test_main_exits_with_failure_for_a_missing_file(missing_dump: Path) -> None:
    """DESIGN.md Backups: backup and restore exit with 1 on failure."""
    assert main(restore_argv(missing_dump)) == 1


@pytest.mark.parametrize("argv", INTERRUPTED_COMMANDS)
def test_main_exits_with_130_when_interrupted(
    monkeypatch: pytest.MonkeyPatch, argv: list[str]
) -> None:
    """DESIGN.md Backups: an interrupted command exits with 130."""
    monkeypatch.setattr(backups, argv[0], interrupt)
    assert main(argv) == 130


@pytest.mark.parametrize("argv", INTERRUPTED_COMMANDS)
def test_main_reports_an_interruption_quietly(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    argv: list[str],
) -> None:
    """DESIGN.md Backups: an interrupted command logs a one-line message instead of a
    traceback.
    """
    monkeypatch.setattr(backups, argv[0], interrupt)
    caplog.set_level(logging.ERROR)
    main(argv)
    assert "Interrupted" in caplog.text
    assert "Traceback" not in caplog.text


@pytest.mark.parametrize(
    ("argv", "expected_restore_hint"),
    [
        pytest.param(["backup"], False, id="backup"),
        pytest.param(RESTORE_COMMAND, True, id="restore"),
    ],
)
def test_main_names_the_set_aside_copy_only_for_an_interrupted_restore(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    argv: list[str],
    expected_restore_hint: bool,
) -> None:
    """DESIGN.md Backups: an interrupted restore's message says where to find the
    original data.
    """
    monkeypatch.setattr(backups, argv[0], interrupt)
    caplog.set_level(logging.ERROR)
    main(argv)
    # Only a restore can leave the original under its set-aside name.
    assert ("_before_restore_" in caplog.text) is expected_restore_hint
