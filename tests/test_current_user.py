"""Tests for the current-user resolver in front of every versioned API request."""

import logging
from collections.abc import Callable, Iterator
from uuid import UUID

import pytest
from constants import ALLOWED_ORIGIN, WRITTEN_USER_ID
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from problems import (
    FORBIDDEN_PROBLEM,
    NOT_FOUND_PROBLEM,
    assert_problem,
)
from records import add_written_user
from sql import count
from sqlalchemy import Connection, tstring

from app.api import current_user
from app.api.dependencies import ConnectionDep, CurrentUserDep
from app.core.config import get_settings
from app.core.dummy_user import DUMMY_USER_ID, DUMMY_USER_NAME
from app.core.errors import ArchivedError
from app.domain.users import User
from app.repositories.users import UserRepository
from app.services.users import get_user

# ====================
# |   Probe routes   |
# ====================


def open_endpoint() -> dict[str, bool]:
    return {"ok": True}


def whoami(user: CurrentUserDep) -> dict[str, str]:
    return {"id": str(user.id), "name": user.name}


def write_then_refuse(connection: ConnectionDep) -> None:
    add_written_user(connection)
    raise ArchivedError


# ============================
# |   Helpers and fixtures   |
# ============================


@pytest.fixture
def probe_client(
    probe_router: APIRouter,
    make_app: Callable[[], FastAPI],
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[TestClient]:
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", ALLOWED_ORIGIN)
    get_settings.cache_clear()
    probe_router.add_api_route("/test/open", open_endpoint)
    probe_router.add_api_route("/test/whoami", whoami)
    probe_router.add_api_route(
        "/test/write-then-refuse", write_then_refuse, methods=["POST"]
    )

    with TestClient(make_app()) as client:
        yield client
    get_settings.cache_clear()


# ===========================
# |   With the dummy user   |
# ===========================


@pytest.mark.usefixtures("dummy_user")
def test_requests_act_as_the_dummy_user(probe_client: TestClient) -> None:
    """DESIGN.md Architecture: in Milestone 1 the current-user resolver resolves every
    request to the seeded dummy user.
    """
    response = probe_client.get("/api/v1/test/whoami")
    assert response.status_code == 200
    assert response.json() == {"id": str(DUMMY_USER_ID), "name": DUMMY_USER_NAME}


@pytest.mark.usefixtures("dummy_user")
def test_the_user_is_looked_up_once_per_request(
    probe_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DESIGN.md Architecture: the current-user resolver looks the user up once per
    request.
    """
    looked_up: list[UUID] = []

    def counting_get_user(user_repo: UserRepository, user_id: UUID) -> User | None:
        looked_up.append(user_id)
        return get_user(user_repo, user_id)

    monkeypatch.setattr(current_user, "get_user", counting_get_user)
    # The endpoint asks for the user, and the resolver has already found it.
    probe_client.get("/api/v1/test/whoami")
    assert looked_up == [DUMMY_USER_ID]


@pytest.mark.usefixtures("dummy_user")
def test_endpoints_that_dont_ask_for_the_user_still_succeed(
    probe_client: TestClient,
) -> None:
    """DESIGN.md Architecture: the current-user resolver runs in front of every request
    to a versioned API path.
    """
    assert probe_client.get("/api/v1/test/open").status_code == 200


@pytest.mark.usefixtures("dummy_user")
def test_a_refused_request_keeps_none_of_its_writes(
    probe_client: TestClient, connection: Connection
) -> None:
    """DESIGN.md Architecture: all the implementations used for one unit of work share a
    single connection, so the business rules in a service run in one database
    transaction.
    """
    response = probe_client.post("/api/v1/test/write-then-refuse")
    assert response.status_code == 409
    written = count(
        connection, tstring(t"SELECT count(*) FROM users WHERE id = {WRITTEN_USER_ID}")
    )
    assert written == 0


# ==============================
# |   Without the dummy user   |
# ==============================


@pytest.mark.parametrize(
    ("method", "path"),
    [
        pytest.param("GET", "/api/v1/test/whoami", id="asks for user"),
        pytest.param("GET", "/api/v1/test/open", id="doesn't ask for user"),
        pytest.param("GET", "/api/v1/test/unknown", id="unknown path"),
        pytest.param("DELETE", "/api/v1/test/open", id="unsupported method"),
        pytest.param("GET", "/api/v2/test/open", id="later version"),
    ],
)
def test_requests_return_forbidden_problem_without_the_dummy_user(
    probe_client: TestClient, method: str, path: str
) -> None:
    """DESIGN.md Errors: the current user is checked first, so without one every request
    to a versioned API path returns 403, even one whose path or method is unknown.
    """
    response = probe_client.request(method, path)
    problem_body = assert_problem(response, 403)
    assert problem_body == FORBIDDEN_PROBLEM


def test_a_missing_dummy_user_logs_a_warning(
    probe_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """DESIGN.md Architecture: a request made while the dummy user is missing logs a
    warning that the dummy user doesn't exist.
    """
    probe_client.get("/api/v1/test/open")
    [record] = [
        record
        for record in caplog.records
        if "The dummy user doesn't exist" in record.getMessage()
    ]
    assert record.levelno == logging.WARNING


def test_forbidden_problem_carries_cors_headers(probe_client: TestClient) -> None:
    """DESIGN.md Architecture: every response, errors included, carries the CORS
    headers.
    """
    response = probe_client.get("/api/v1/test/open", headers={"Origin": ALLOWED_ORIGIN})
    assert response.status_code == 403
    assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN


# =================================
# |   Outside the versioned API   |
# =================================


def test_health_endpoints_dont_need_the_dummy_user(probe_client: TestClient) -> None:
    """DESIGN.md Architecture: the endpoints outside the versioned API paths don't need
    a current user.
    """
    assert probe_client.get("/health/live").status_code == 200


def test_unversioned_api_paths_dont_need_the_dummy_user(
    probe_client: TestClient,
) -> None:
    """DESIGN.md Architecture: the endpoints outside the versioned API paths don't need
    a current user.
    """
    response = probe_client.get("/api/test/unknown")
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM
