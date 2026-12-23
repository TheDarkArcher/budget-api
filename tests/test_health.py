"""Tests for the health endpoints."""

import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from problems import INTERNAL_ERROR_PROBLEM, assert_exception_logged, assert_problem

from app import __version__
from app.api.health import get_health_checks
from app.services import health
from app.services.health import HealthCheck, HealthCheckError

# ============================
# |   Helpers and fixtures   |
# ============================


TIMEOUT_SECONDS = 0.2
# The checks of a health body whose database check passes, and of one whose hanging
# check timed out.
DATABASE_OK = {"database": {"status": "ok"}}
HANGS_TIMED_OUT = {"hangs": {"status": "error", "error": "Timed out"}}


def expected_health(
    status: str, checks: dict[str, Any] | None = None, build: str | None = None
) -> dict[str, Any]:
    """The health body with the status and version, and the checks and build given."""
    body: dict[str, Any] = {"status": status, "version": __version__}
    if checks is not None:
        body["checks"] = checks
    if build is not None:
        body["build"] = build
    return body


def use_checks(app: FastAPI, checks: dict[str, HealthCheck]) -> None:
    async def override() -> dict[str, HealthCheck]:
        return checks

    app.dependency_overrides[get_health_checks] = override


def without_latency(body: dict[str, Any]) -> dict[str, Any]:
    """Assert every check has a latency and return the body without them.

    Latencies vary from run to run, so tests compare the rest of the body.
    """
    checks = {}
    for name, check in body["checks"].items():
        assert isinstance(check.get("latencyMs"), int)
        checks[name] = {
            key: value for key, value in check.items() if key != "latencyMs"
        }
    return {**body, "checks": checks}


def raise_a_bug() -> None:
    raise RuntimeError("bug in the check")


def check_threads(name: str) -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name == f"health-check-{name}"]


@pytest.fixture(autouse=True)
def no_checks_in_flight(monkeypatch: pytest.MonkeyPatch) -> None:
    # Each test starts with no runs left over from earlier tests.
    monkeypatch.setattr(health, "_in_flight", {})


@pytest.fixture
def short_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(health, "CHECK_TIMEOUT_SECONDS", TIMEOUT_SECONDS)


@pytest.fixture
def release() -> Iterator[threading.Event]:
    event = threading.Event()
    yield event
    event.set()


@pytest.fixture
def hanging_check(app: FastAPI, release: threading.Event) -> None:
    """Make readiness run one check, "hangs", that waits until the test ends."""

    def hangs() -> None:
        release.wait()

    use_checks(app, {"hangs": hangs})


# ================
# |   Liveness   |
# ================


@pytest.mark.usefixtures("no_build_label")
def test_live_returns_ok_with_the_version(client: TestClient) -> None:
    """DESIGN.md Health: GET /health/live checks if the process responds."""
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == expected_health("ok")


@pytest.mark.usefixtures("unreachable_database", "no_build_label")
def test_live_does_not_check_the_database(client: TestClient) -> None:
    """DESIGN.md Health: GET /health/live does not check any subsystems, so a database
    outage never restarts the app.
    """
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == expected_health("ok")


# ===================
# |   Build label   |
# ===================


def test_health_reports_build_label_when_set(
    client: TestClient, build_label: str
) -> None:
    """DESIGN.md Versioning: /health endpoints report the build label as build alongside
    version.
    """
    live = client.get("/health/live").json()
    ready = client.get("/health/ready").json()
    assert live == expected_health("ok", build=build_label)
    assert without_latency(ready) == expected_health(
        "ok", DATABASE_OK, build=build_label
    )


@pytest.mark.usefixtures("no_build_label")
def test_health_omits_build_label_when_unset(client: TestClient) -> None:
    """DESIGN.md Versioning: /health endpoints leave build out when no label is set."""
    live = client.get("/health/live").json()
    ready = client.get("/health/ready").json()
    assert live == expected_health("ok")
    assert without_latency(ready) == expected_health("ok", DATABASE_OK)


# =================
# |   Readiness   |
# =================


@pytest.mark.usefixtures("no_build_label")
def test_ready_returns_ok_when_every_check_passes(client: TestClient) -> None:
    """DESIGN.md Health: GET /health/ready returns 200 when every subsystem check
    passes.
    """
    response = client.get("/health/ready")
    assert response.status_code == 200
    assert without_latency(response.json()) == expected_health("ok", DATABASE_OK)


@pytest.mark.usefixtures("unreachable_database", "no_build_label")
def test_ready_returns_error_when_the_database_is_unavailable(
    client: TestClient,
) -> None:
    """DESIGN.md Health: GET /health/ready returns 503 when a check fails, reporting it
    with its error.
    """
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert without_latency(response.json()) == expected_health(
        "error", {"database": {"status": "error", "error": "Database unavailable"}}
    )


@pytest.mark.usefixtures("no_build_label")
def test_ready_reports_each_check_when_one_fails(
    app: FastAPI, client: TestClient
) -> None:
    """DESIGN.md Health: GET /health/ready returns 503 when any check fails, with the
    same health body and any failing check marked.
    """

    def fails() -> None:
        raise HealthCheckError("Cache unavailable")

    use_checks(app, {"passes": lambda: None, "fails": fails})
    response = client.get("/health/ready")
    assert response.status_code == 503
    assert without_latency(response.json()) == expected_health(
        "error",
        {
            "passes": {"status": "ok"},
            "fails": {"status": "error", "error": "Cache unavailable"},
        },
    )


@pytest.mark.usefixtures("short_timeout", "no_build_label", "hanging_check")
def test_ready_reports_a_check_that_runs_out_of_time_as_timed_out(
    client: TestClient,
) -> None:
    """DESIGN.md Health: a readiness check that runs out of time reports Timed out with
    its latency.
    """
    start = time.perf_counter()
    response = client.get("/health/ready")
    assert time.perf_counter() - start < TIMEOUT_SECONDS + 0.5
    assert response.status_code == 503
    assert without_latency(response.json()) == expected_health("error", HANGS_TIMED_OUT)


@pytest.mark.usefixtures("short_timeout", "no_build_label", "hanging_check")
def test_ready_does_not_start_again_a_check_still_running_from_an_earlier_request(
    client: TestClient,
) -> None:
    """DESIGN.md Health: a readiness check still running from an earlier request isn't
    started again.
    """
    client.get("/health/ready")
    client.get("/health/ready")
    assert len(check_threads("hangs")) == 1


@pytest.mark.usefixtures("short_timeout", "no_build_label", "hanging_check")
def test_ready_reports_a_check_still_running_from_an_earlier_request_at_once(
    client: TestClient,
) -> None:
    """DESIGN.md Health: a readiness check still running from an earlier request is
    reported as Timed out with no latency.
    """
    client.get("/health/ready")
    start = time.perf_counter()
    response = client.get("/health/ready")
    assert time.perf_counter() - start < TIMEOUT_SECONDS
    assert response.status_code == 503
    # Still running from the first request, so it has no latency of its own.
    assert response.json() == expected_health("error", HANGS_TIMED_OUT)


def test_ready_runs_checks_concurrently(app: FastAPI, client: TestClient) -> None:
    """DESIGN.md Health: the readiness checks run concurrently."""
    # Each check waits for the other to start, so run one at a time they
    # would break the barrier and fail the request.
    barrier = threading.Barrier(2, timeout=1)

    def meets_the_other() -> None:
        barrier.wait()

    use_checks(app, {"a": meets_the_other, "b": meets_the_other})
    assert client.get("/health/ready").status_code == 200


def test_unexpected_error_in_a_check_returns_internal_error_problem(
    app: FastAPI, client: TestClient
) -> None:
    """DESIGN.md Health: a readiness check that fails with an unexpected error returns
    the 500 problem instead of the health body.
    """
    use_checks(app, {"broken": raise_a_bug})
    response = client.get("/health/ready")
    # A server error, not a 503 that reports the check as merely unhealthy.
    problem_body = assert_problem(response, 500)
    assert problem_body == INTERNAL_ERROR_PROBLEM


def test_unexpected_error_in_a_check_is_logged(
    app: FastAPI, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """DESIGN.md Architecture: an unexpected error is logged with its traceback,
    including from a readiness check.
    """
    use_checks(app, {"broken": raise_a_bug})
    client.get("/health/ready")
    assert_exception_logged(caplog, "bug in the check")
