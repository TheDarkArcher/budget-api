"""Tests for repeating create requests safely with an ``Idempotency-Key``."""

import time
from collections.abc import Callable, Generator, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal
from functools import partial
from typing import Any
from uuid import UUID, uuid4

import httpx2
import pytest
from fastapi import APIRouter, FastAPI, Response
from fastapi.testclient import TestClient
from problems import (
    VALIDATION_PROBLEM,
    assert_problem,
    expected_parameter_validation_problem,
    without_error_details,
)
from pydantic import Field
from records import PAYEES, add_payee, add_user, table_rows_count
from sql import one, one_row, run
from sqlalchemy import Connection, Engine, tstring

from app.api.dependencies import ConnectionDep, CurrentUserDep, IdempotentCreateDep
from app.api.idempotency import IdempotentCreate, NewRecord
from app.api.problems import IDEMPOTENCY_KEY_MISMATCH, ProblemError
from app.core.errors import NameConflictError
from app.repositories.idempotency_keys import SQLIdempotencyKeyRepository
from app.schemas.base import ApiModel, RequestBody
from app.schemas.fields import DecimalString, Name

# =====================
# |   Probe creates   |
# =====================


KEY = "8e03978e-40d5-43e8-bc93-6894a57f9324"
PATH = "/api/v1/payees"
# How long a repeat has to start waiting, or to finish once it can.
DEADLINE_SECONDS = 10


class PayeeBody(RequestBody):
    name: Name
    credit_limit: DecimalString = Decimal(0)
    tag_ids: list[UUID] = Field(default_factory=list)


class PayeeResponse(ApiModel):
    payee_id: UUID
    name: str


BODY = PayeeBody(name="Milk Shop")
OTHER_BODY = PayeeBody(name="Corner Store")


def idempotent_create(
    connection: Connection,
    user: UUID | None,
    key: str | None = KEY,
    method: str = "POST",
    path: str = PATH,
) -> IdempotentCreate:
    repo = SQLIdempotencyKeyRepository(connection)
    return IdempotentCreate(repo, user, method, path, key)


def payee_creator(connection: Connection, owner: UUID) -> Callable[[], NewRecord]:
    # Every payee has its own name, so only the key can make a repeat wait.
    def create() -> NewRecord:
        name = f"Payee {uuid4()}"
        payee = add_payee(connection, owner, name)
        record = PayeeResponse(payee_id=payee, name=name)
        return NewRecord(record, f"{PATH}/{payee}")

    return create


def create_payee(
    connection: Connection, user: UUID, body: PayeeBody = BODY, key: str | None = KEY
) -> Response:
    # In a transaction, as get_connection gives every endpoint.
    with connection.begin_nested():
        return idempotent_create(connection, user, key).run(
            body, payee_creator(connection, user)
        )


def post_probe_payee(
    body: PayeeBody,
    creation: IdempotentCreateDep,
    connection: ConnectionDep,
    user: CurrentUserDep,
) -> Response:
    return creation.run(body, payee_creator(connection, user.id))


# ============================
# |   Helpers and fixtures   |
# ============================


def post_payee(client: TestClient, keys: list[str]) -> httpx2.Response:
    return client.post(
        "/api/v1/test/payees",
        json={"name": "Milk Shop"},
        headers=[("Idempotency-Key", key) for key in keys],
    )


def expected_created_response(
    connection: Connection, user: UUID
) -> tuple[int, bytes, str, str]:
    """The response the create of the user's only payee should send."""
    payee, name = one_row(
        connection, tstring(t"SELECT id, name FROM payees WHERE user_id = {user}")
    )
    return (
        201,
        f'{{"payeeId":"{payee}","name":"{name}"}}'.encode(),
        "application/json",
        f"/api/v1/payees/{payee}",
    )


def sent_parts(response: Response) -> tuple[int, bytes, str, str]:
    return (
        response.status_code,
        bytes(response.body),
        response.headers["content-type"],
        response.headers["location"],
    )


payees_count = partial(table_rows_count, PAYEES)


def age_key(connection: Connection, age: timedelta) -> None:
    run(
        connection,
        tstring(t"""
            UPDATE idempotency_keys
            SET created_at = now() - {age}::interval
            WHERE key = {KEY}
        """),
    )


def wait_until_blocked(engine: Engine, waiting: int, blocking: int) -> None:
    deadline = time.monotonic() + DEADLINE_SECONDS
    with engine.connect() as connection:
        while blocking not in one(
            connection, tstring(t"SELECT pg_blocking_pids({waiting})")
        ):
            assert time.monotonic() < deadline, "the repeat never waited"
            time.sleep(0.01)


@contextmanager
def waiting_repeat(
    engine: Engine, user: UUID
) -> Generator[tuple[Connection, Response, Future[Response]]]:
    """Create a payee, leave it uncommitted, and repeat the request meanwhile."""

    def repeat() -> Response:
        response = create_payee(second, user)
        second.commit()
        return response

    # The first request's connection closes before the thread is waited for, so
    # a failing test never leaves the repeat waiting.
    with (
        engine.connect() as second,
        ThreadPoolExecutor(max_workers=1) as executor,
        engine.connect() as first,
    ):
        response = create_payee(first, user)
        first_pid = one(first, tstring(t"SELECT pg_backend_pid()"))
        second_pid = one(second, tstring(t"SELECT pg_backend_pid()"))
        second.rollback()
        future = executor.submit(repeat)
        wait_until_blocked(engine, waiting=second_pid, blocking=first_pid)
        yield first, response, future


def documented_idempotency_key(client: TestClient) -> dict[str, Any]:
    """Return the probe create's documented Idempotency-Key parameter."""
    paths = client.get("/openapi.json").json()["paths"]
    parameters = paths["/api/v1/test/payees"]["post"]["parameters"]
    key: dict[str, Any]
    [key] = [
        parameter for parameter in parameters if parameter["name"] == "Idempotency-Key"
    ]
    return key


@pytest.fixture
def user(connection: Connection) -> UUID:
    return add_user(connection, "Alice")


@pytest.fixture
def other_user(connection: Connection) -> UUID:
    return add_user(connection, "Bob")


@pytest.fixture
def probe_client(
    probe_router: APIRouter, make_app: Callable[[], FastAPI]
) -> Iterator[TestClient]:
    probe_router.add_api_route("/test/payees", post_probe_payee, methods=["POST"])

    with TestClient(make_app()) as client:
        yield client


@pytest.fixture
def committed_user(engine: Engine) -> Iterator[UUID]:
    with engine.begin() as connection:
        user = add_user(connection, "Carol")
    yield user
    with engine.begin() as connection:
        run(connection, tstring(t"DELETE FROM payees WHERE user_id = {user}"))
        run(connection, tstring(t"DELETE FROM users WHERE id = {user}"))


# ==============================
# |   Idempotency-Key header   |
# ==============================


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize(
    "key", [pytest.param("", id="empty"), pytest.param("k" * 256, id="too long")]
)
def test_idempotency_key_outside_its_length_returns_validation_problem(
    probe_client: TestClient, key: str
) -> None:
    """DESIGN.md Conventions: an Idempotency-Key header is 1 to 255 characters."""
    response = post_payee(probe_client, [key])
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_parameter_validation_problem(
        "Idempotency-Key"
    )


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize(
    "key", [pytest.param("k", id="shortest"), pytest.param("k" * 255, id="longest")]
)
def test_idempotency_key_within_its_length_is_accepted(
    probe_client: TestClient, key: str
) -> None:
    """DESIGN.md Conventions: an Idempotency-Key header is 1 to 255 characters."""
    assert post_payee(probe_client, [key]).status_code == 201


@pytest.mark.usefixtures("dummy_user")
def test_idempotency_key_sent_twice_returns_validation_problem(
    probe_client: TestClient,
) -> None:
    """DESIGN.md Conventions: the Idempotency-Key header may be sent only once."""
    response = post_payee(probe_client, ["a", "b"])
    problem_body = assert_problem(response, 422)
    assert problem_body == {
        **VALIDATION_PROBLEM,
        "errors": [
            {
                "detail": "Send this parameter only once.",
                "parameter": "Idempotency-Key",
            }
        ],
    }


def test_idempotency_key_is_documented_with_its_lifetime(
    probe_client: TestClient,
) -> None:
    """DESIGN.md OpenAPI: the Idempotency-Key description says how long a key lasts."""
    assert "24 hours" in documented_idempotency_key(probe_client)["description"]


def test_idempotency_key_is_documented_with_its_length(
    probe_client: TestClient,
) -> None:
    """DESIGN.md OpenAPI: a parameter's schema carries the constraints it can express,
    such as lengths.
    """
    assert documented_idempotency_key(probe_client)["schema"] == {
        "type": "string",
        "minLength": 1,
        "maxLength": 255,
        "title": "Idempotency Key",
    }


# ==============================
# |   Requests without a key   |
# ==============================


def test_request_without_a_key_creates_its_record(
    connection: Connection, user: UUID
) -> None:
    """DESIGN.md Conventions: every POST that creates a record accepts an optional
    Idempotency-Key header.
    """
    response = create_payee(connection, user, key=None)
    assert sent_parts(response) == expected_created_response(connection, user)


def test_requests_without_a_key_are_never_repeats(
    connection: Connection, user: UUID
) -> None:
    """DESIGN.md Conventions: every POST that creates a record accepts an optional
    Idempotency-Key header.
    """
    create_payee(connection, user, key=None)
    create_payee(connection, user, key=None)
    assert payees_count(connection, user) == 2


# ===============
# |   Repeats   |
# ===============


def test_repeat_returns_the_original_response(
    connection: Connection, user: UUID
) -> None:
    """DESIGN.md Conventions: a repeat with the same key and request returns the
    original response.
    """
    original = create_payee(connection, user)
    repeat = create_payee(connection, user)
    assert sent_parts(repeat) == sent_parts(original)


@pytest.mark.parametrize(
    ("original", "repeat"),
    [
        pytest.param(
            '{"name": "Milk Shop", "creditLimit": "5"}',
            '{"creditLimit": "5", "name": "Milk Shop"}',
            id="key order",
        ),
        pytest.param(
            '{"name": "Milk Shop"}', '{\n  "name":"Milk Shop"\n}', id="JSON whitespace"
        ),
        pytest.param(
            '{"name": "Milk Shop"}', '{"name": " Milk Shop "}', id="trimmed whitespace"
        ),
        pytest.param(
            '{"name": "Milk Shop", "creditLimit": "5"}',
            '{"name": "Milk Shop", "creditLimit": "5.0"}',
            id="trailing zero",
        ),
        pytest.param(
            '{"name": "Milk Shop"}',
            '{"name": "Milk Shop", "creditLimit": "0", "tagIds": []}',
            id="defaults",
        ),
    ],
)
def test_requests_are_the_same_if_their_bodies_match_after_validation(
    connection: Connection, user: UUID, original: str, repeat: str
) -> None:
    """DESIGN.md Conventions: two requests are the same when they have the same method,
    path and body after validation.
    """
    first = create_payee(connection, user, PayeeBody.model_validate_json(original))
    second = create_payee(connection, user, PayeeBody.model_validate_json(repeat))
    assert sent_parts(second) == sent_parts(first)


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        pytest.param("PUT", PATH, BODY, id="method"),
        pytest.param("POST", "/api/v1/tags", BODY, id="path"),
        pytest.param("POST", PATH, OTHER_BODY, id="body"),
    ],
)
def test_key_reused_with_a_different_request_returns_mismatch_problem(
    connection: Connection, user: UUID, method: str, path: str, body: PayeeBody
) -> None:
    """DESIGN.md Conventions: the same key with a different request is rejected with
    /problems/idempotency-key-mismatch.
    """
    create_payee(connection, user)
    creation = idempotent_create(connection, user, method=method, path=path)
    with pytest.raises(ProblemError) as raised:
        creation.run(body, payee_creator(connection, user))
    assert raised.value.problem_type == IDEMPOTENCY_KEY_MISMATCH


# =================
# |   Key scope   |
# =================


def test_users_can_use_the_same_key(
    connection: Connection, user: UUID, other_user: UUID
) -> None:
    """DESIGN.md Conventions: an idempotency key is scoped to the user who sent it."""
    create_payee(connection, user)
    response = create_payee(connection, other_user)
    assert sent_parts(response) == expected_created_response(connection, other_user)


def test_key_sent_with_no_user_is_kept_apart_from_users_keys(
    connection: Connection, user: UUID, other_user: UUID
) -> None:
    """DESIGN.md Conventions: an idempotency key is scoped to the user who sent it, or
    to requests with no user.
    """
    create_payee(connection, user)
    creation = idempotent_create(connection, None)
    original = creation.run(BODY, payee_creator(connection, other_user))
    assert sent_parts(original) == expected_created_response(connection, other_user)


# ====================
# |   Key lifetime   |
# ====================


def test_key_lasts_24_hours(connection: Connection, user: UUID) -> None:
    """DESIGN.md Conventions: an idempotency key lasts 24 hours."""
    original = create_payee(connection, user)
    age_key(connection, timedelta(hours=23, minutes=59))
    repeat = create_payee(connection, user)
    assert sent_parts(repeat) == sent_parts(original)


def test_key_can_be_reused_after_24_hours(connection: Connection, user: UUID) -> None:
    """DESIGN.md Conventions: an idempotency key lasts 24 hours."""
    create_payee(connection, user)
    age_key(connection, timedelta(hours=24, minutes=1))
    original = create_payee(connection, user, OTHER_BODY)
    repeat = create_payee(connection, user, OTHER_BODY)
    assert sent_parts(repeat) == sent_parts(original)
    assert payees_count(connection, user) == 2


# ======================
# |   Failed creates   |
# ======================


def test_failed_create_is_not_stored(connection: Connection, user: UUID) -> None:
    """DESIGN.md Conventions: only successful creates are stored against an idempotency
    key.
    """

    def fail() -> NewRecord:
        raise NameConflictError

    with pytest.raises(NameConflictError), connection.begin_nested():
        idempotent_create(connection, user).run(BODY, fail)
    response = create_payee(connection, user)
    assert sent_parts(response) == expected_created_response(connection, user)


# ==========================
# |   Concurrent repeats   |
# ==========================


def test_repeat_waits_for_the_first_request_and_replays_its_response(
    engine: Engine, committed_user: UUID
) -> None:
    """DESIGN.md Conventions: a repeat sent while the first request is still running
    waits for it.
    """
    with waiting_repeat(engine, committed_user) as (first, original, repeat):
        first.commit()
        replayed = repeat.result(DEADLINE_SECONDS)
    assert sent_parts(replayed) == sent_parts(original)


def test_repeat_waits_for_the_first_request_and_creates_if_it_fails(
    engine: Engine, connection: Connection, committed_user: UUID
) -> None:
    """DESIGN.md Conventions: only successful creates are stored."""
    with waiting_repeat(engine, committed_user) as (first, original, repeat):
        first.rollback()
        created = repeat.result(DEADLINE_SECONDS)
    assert sent_parts(created) == expected_created_response(connection, committed_user)
    assert sent_parts(created) != sent_parts(original)
