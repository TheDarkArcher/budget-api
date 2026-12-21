"""Tests for the CORS configuration."""

from collections.abc import Iterator

import pytest
from constants import ALLOWED_ORIGIN
from fastapi.testclient import TestClient
from httpx2 import Response

from app.core.config import get_settings
from app.main import create_app

# ============================
# |   Helpers and fixtures   |
# ============================


SECOND = "http://second.test"
OTHER = "http://elsewhere.test"


def preflight(
    client: TestClient,
    origin: str,
    method: str = "GET",
    request_headers: str | None = None,
) -> Response:
    headers = {"Origin": origin, "Access-Control-Request-Method": method}
    if request_headers is not None:
        headers["Access-Control-Request-Headers"] = request_headers
    return client.options("/health/live", headers=headers)


@pytest.fixture
def cors_client() -> Iterator[TestClient]:
    with pytest.MonkeyPatch.context() as mp:
        # Settings require a database URL, but these requests never connect.
        mp.setenv("DATABASE_URL", "postgresql://user:password@db.test/budget")
        mp.setenv("CORS_ALLOWED_ORIGINS", f"{ALLOWED_ORIGIN}, {SECOND}")
        get_settings.cache_clear()
        with TestClient(create_app()) as client:
            yield client
    get_settings.cache_clear()


# ==========================
# |   Preflight requests   |
# ==========================


def test_preflight_from_allowed_origin_is_allowed(cors_client: TestClient) -> None:
    """DESIGN.md Architecture: CORS allowed origins come from CORS_ALLOWED_ORIGINS."""
    response = preflight(cors_client, ALLOWED_ORIGIN)
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN


def test_preflight_from_other_origin_is_refused(cors_client: TestClient) -> None:
    """DESIGN.md Architecture: CORS allowed origins come from CORS_ALLOWED_ORIGINS."""
    response = preflight(cors_client, OTHER)
    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


def test_preflight_to_the_api_needs_no_current_user(cors_client: TestClient) -> None:
    """DESIGN.md Architecture: CORS preflight requests are answered before the
    current-user resolver.
    """
    response = cors_client.options(
        "/api/v1/me",
        headers={"Origin": ALLOWED_ORIGIN, "Access-Control-Request-Method": "GET"},
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN


@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "DELETE"])
def test_preflight_for_method_in_the_api_is_allowed(
    cors_client: TestClient, method: str
) -> None:
    """DESIGN.md Architecture: CORS preflight requests may ask for GET, POST, PUT and
    DELETE.
    """
    assert preflight(cors_client, ALLOWED_ORIGIN, method=method).status_code == 200


@pytest.mark.parametrize("method", ["PATCH", "TRACE"])
def test_preflight_for_method_not_in_the_api_is_refused(
    cors_client: TestClient, method: str
) -> None:
    """DESIGN.md Architecture: a CORS preflight request for a method the API doesn't use
    is refused.
    """
    assert preflight(cors_client, ALLOWED_ORIGIN, method=method).status_code == 400


@pytest.mark.parametrize("header", ["Content-Type", "Idempotency-Key"])
def test_preflight_for_header_in_the_api_is_allowed(
    cors_client: TestClient, header: str
) -> None:
    """DESIGN.md Architecture: CORS preflight requests may ask for the request headers
    Content-Type and Idempotency-Key.
    """
    response = preflight(cors_client, ALLOWED_ORIGIN, request_headers=header)
    assert response.status_code == 200


def test_preflight_for_unlisted_header_is_refused(cors_client: TestClient) -> None:
    """DESIGN.md Architecture: a CORS preflight request for any other request header is
    refused.
    """
    response = preflight(cors_client, ALLOWED_ORIGIN, request_headers="Authorization")
    assert response.status_code == 400


@pytest.mark.parametrize("origin", [ALLOWED_ORIGIN, SECOND])
def test_every_listed_origin_is_allowed_after_trimming(
    cors_client: TestClient, origin: str
) -> None:
    """DESIGN.md Architecture: CORS_ALLOWED_ORIGINS is a comma-separated list in which
    spaces around each origin are ignored.
    """
    response = preflight(cors_client, origin)
    assert response.headers["access-control-allow-origin"] == origin


# =================
# |   Responses   |
# =================


def test_response_echoes_an_allowed_origin(cors_client: TestClient) -> None:
    """DESIGN.md Architecture: every response carries the CORS headers."""
    response = cors_client.get("/health/live", headers={"Origin": ALLOWED_ORIGIN})
    assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN


def test_response_exposes_location_to_allowed_origin(cors_client: TestClient) -> None:
    """DESIGN.md Architecture: responses expose the Location header, so a browser client
    on an allowed origin can read it.
    """
    response = cors_client.get("/health/live", headers={"Origin": ALLOWED_ORIGIN})
    assert response.headers["access-control-expose-headers"] == "Location"


def test_response_to_other_origin_has_no_cors_headers(
    cors_client: TestClient,
) -> None:
    """DESIGN.md Architecture: CORS allowed origins come from CORS_ALLOWED_ORIGINS."""
    response = cors_client.get("/health/live", headers={"Origin": OTHER})
    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers
