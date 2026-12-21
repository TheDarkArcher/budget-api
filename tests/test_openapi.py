"""Tests for how ``app.api.openapi`` documents the API's error responses."""

from collections.abc import Callable, Iterator
from uuid import UUID

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from app.api.openapi import documented_problem
from app.schemas.base import ApiModel


class ProbeBody(ApiModel):
    page_size: int


def accept_body(body: ProbeBody) -> dict[str, bool]:
    return {"ok": True}


def get_thing(thing_id: UUID) -> dict[str, bool]:
    return {"ok": True}


def replace_thing(thing_id: UUID, body: ProbeBody) -> dict[str, bool]:
    return {"ok": True}


@pytest.fixture
def probe_client(
    probe_router: APIRouter, make_app: Callable[[], FastAPI]
) -> Iterator[TestClient]:
    probe_router.add_api_route("/test/body", accept_body, methods=["POST"])
    probe_router.add_api_route("/test/things/{thing_id}", get_thing, methods=["GET"])
    probe_router.add_api_route(
        "/test/things/{thing_id}", replace_thing, methods=["PUT"]
    )
    probe_router.add_api_route(
        "/test/documented-conflict",
        accept_body,
        methods=["POST"],
        responses={409: documented_problem("The name is already in use")},
    )

    with TestClient(make_app()) as client:
        yield client


def test_declared_problem_response_is_documented_as_problem_json(
    probe_client: TestClient,
) -> None:
    """DESIGN.md OpenAPI: the plain problem schema is used for about:blank."""
    paths = probe_client.get("/openapi.json").json()["paths"]
    responses = paths["/api/v1/test/documented-conflict"]["post"]["responses"]
    assert responses["409"]["content"] == {
        "application/problem+json": {"schema": {"$ref": "#/components/schemas/Problem"}}
    }


def test_only_operations_that_can_fail_validation_document_it(
    probe_client: TestClient,
) -> None:
    """DESIGN.md OpenAPI: an operation whose only input is its path doesn't document a
    422 response, since a malformed path id returns 404.
    """
    # A malformed path id returns 404, so an operation whose only input is
    # its path can't return 422.
    thing = probe_client.get("/openapi.json").json()["paths"][
        "/api/v1/test/things/{thing_id}"
    ]
    assert "422" not in thing["get"]["responses"]
    assert "422" in thing["put"]["responses"]


def test_validation_failure_is_documented_as_a_problem(
    probe_client: TestClient,
) -> None:
    """DESIGN.md OpenAPI: each operation's response for a status references the schema
    of the problem type it can return with that status.
    """
    paths = probe_client.get("/openapi.json").json()["paths"]
    responses = paths["/api/v1/test/body"]["post"]["responses"]
    assert responses["422"]["content"] == {
        "application/problem+json": {
            "schema": {"$ref": "#/components/schemas/ValidationProblem"}
        }
    }


def test_validation_failure_description_names_its_problem_type(
    probe_client: TestClient,
) -> None:
    """DESIGN.md OpenAPI: a 422 response's description names each problem type the
    operation can return with that status.
    """
    paths = probe_client.get("/openapi.json").json()["paths"]
    responses = paths["/api/v1/test/body"]["post"]["responses"]
    assert responses["422"]["description"] == (
        "The request isn't valid (`/problems/validation`); `errors` lists each problem"
    )


def test_validation_failure_leaves_out_the_default_validation_schemas(
    probe_client: TestClient,
) -> None:
    """DESIGN.md OpenAPI: FastAPI's default validation schemas, HTTPValidationError and
    ValidationError, are left out.
    """
    schemas = probe_client.get("/openapi.json").json()["components"]["schemas"]
    assert "HTTPValidationError" not in schemas
    assert "ValidationError" not in schemas


def test_problem_schema_documents_members_as_sent(probe_client: TestClient) -> None:
    """DESIGN.md Errors: a problem has the members type, title, status and detail."""
    problem = probe_client.get("/openapi.json").json()["components"]["schemas"][
        "Problem"
    ]
    assert problem["required"] == ["type", "title", "status", "detail"]


def test_problem_schema_documents_errors_as_an_array(probe_client: TestClient) -> None:
    """DESIGN.md Errors: a problem's errors member is an array of field-level
    problems.
    """
    problem = probe_client.get("/openapi.json").json()["components"]["schemas"][
        "Problem"
    ]
    assert problem["properties"]["errors"]["type"] == "array"


def test_problem_error_entry_schema_documents_members_as_sent(
    probe_client: TestClient,
) -> None:
    """DESIGN.md Errors: each errors entry has a detail and either a pointer or a
    parameter.
    """
    entry = probe_client.get("/openapi.json").json()["components"]["schemas"][
        "ProblemErrorEntry"
    ]
    assert entry["required"] == ["detail"]
    assert entry["properties"]["pointer"]["type"] == "string"
    assert entry["properties"]["parameter"]["type"] == "string"
