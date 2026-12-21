"""Tests for the ``/api/v1/tags`` endpoints."""

from functools import partial
from uuid import UUID

import httpx2
import pytest
from constants import IDEMPOTENCY_KEY
from fastapi.testclient import TestClient
from problems import (
    NOT_FOUND_PROBLEM,
    assert_problem,
    expected_body_validation_problem,
    expected_name_conflict_problem,
    expected_parameter_validation_problem,
    without_error_details,
)
from records import (
    TAGS,
    World,
    add_tag,
    table_id_named,
    table_rows_count,
)
from responses import expected_page, expected_tag, response_parts
from sqlalchemy import Connection

# ============================
# |   Helpers and fixtures   |
# ============================


PATH = "/api/v1/tags"


def post_tag(client: TestClient, name: str, key: str | None = None) -> httpx2.Response:
    headers = {} if key is None else {"Idempotency-Key": key}
    return client.post(PATH, json={"name": name}, headers=headers)


def put_tag(
    client: TestClient, tag_id: UUID | str, body: dict[str, str]
) -> httpx2.Response:
    return client.put(f"{PATH}/{tag_id}", json=body)


tag_id_named = partial(table_id_named, TAGS)
tags_count = partial(table_rows_count, TAGS)


# ============
# |   List   |
# ============


def test_list_returns_rows_with_only_their_id_and_name(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: tags carry only their id and name."""
    organic = add_tag(connection, dummy_user, "Organic")
    response = client.get(PATH)
    assert response.status_code == 200
    assert response.json() == expected_page(
        [expected_tag(organic, "Organic")], total_items=1, total_pages=1
    )


def test_list_leaves_out_another_users_tags(
    client: TestClient, connection: Connection, alice: World, dummy_user: UUID
) -> None:
    """DESIGN.md Users (Skeleton): each user only ever sees their own data."""
    add_tag(connection, alice.user, "Bulk")
    organic = add_tag(connection, dummy_user, "Organic")
    response = client.get(PATH)
    assert response.status_code == 200
    assert response.json() == expected_page(
        [expected_tag(organic, "Organic")], total_items=1, total_pages=1
    )


@pytest.mark.usefixtures("dummy_user")
def test_list_returns_validation_problem_for_a_sort_other_than_name(
    client: TestClient,
) -> None:
    """DESIGN.md Lookup Resources: ?sort= accepts only name on every lookup but
    items.
    """
    response = client.get(PATH, params={"sort": "itemCategory"})
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_parameter_validation_problem(
        "sort"
    )


# ==============
# |   Create   |
# ==============


def test_create_returns_created_with_the_tags_location(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Status Codes: 201 for created, with a Location header holding the new
    record's path.
    """
    response = post_tag(client, "Dairy")
    tag_id = tag_id_named(connection, "Dairy", dummy_user)
    assert response.status_code == 201
    assert response.headers["location"] == f"{PATH}/{tag_id}"


def test_create_returns_the_new_tag(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: tags carry only their id and name."""
    response = post_tag(client, "Dairy")
    tag_id = tag_id_named(connection, "Dairy", dummy_user)
    assert response.status_code == 201
    assert response.json() == expected_tag(tag_id, "Dairy")


@pytest.mark.usefixtures("dummy_user")
def test_create_repeated_with_the_same_idempotency_key_replays_it(
    client: TestClient,
) -> None:
    """DESIGN.md Conventions: a repeat with the same Idempotency-Key and request returns
    the original response.
    """
    first = post_tag(client, "Dairy", IDEMPOTENCY_KEY)
    repeat = post_tag(client, "Dairy", IDEMPOTENCY_KEY)
    assert response_parts(repeat) == response_parts(first)


def test_create_repeated_with_the_same_idempotency_key_creates_one_tag(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Conventions: a repeat with the same Idempotency-Key and request creates
    no second record.
    """
    post_tag(client, "Dairy", IDEMPOTENCY_KEY)
    post_tag(client, "Dairy", IDEMPOTENCY_KEY)
    assert tags_count(connection, dummy_user) == 1


def test_create_returns_name_conflict_problem_for_a_name_in_use_ignoring_case(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Archiving and Deleting: tag names are unique per user, ignoring
    case.
    """
    tag_id = add_tag(connection, dummy_user, "Dairy")
    response = post_tag(client, "DAIRY")
    problem_body = assert_problem(response, 409)
    assert problem_body == expected_name_conflict_problem(
        "tag", expected_tag(tag_id, "Dairy")
    )


def test_create_accepts_a_name_another_user_has(
    client: TestClient, connection: Connection, alice: World, dummy_user: UUID
) -> None:
    """DESIGN.md Archiving and Deleting: names are unique per user."""
    add_tag(connection, alice.user, "Organic")
    response = post_tag(client, "Organic")
    tag_id = tag_id_named(connection, "Organic", dummy_user)
    assert response.status_code == 201
    assert response.json() == expected_tag(tag_id, "Organic")


def test_create_documents_its_name_conflict_problem(client: TestClient) -> None:
    """DESIGN.md OpenAPI: a problem type with extension members has a schema for each
    resource that returns it.
    """
    document = client.get("/openapi.json").json()
    operation = document["paths"][PATH]["post"]
    schemas = document["components"]["schemas"]
    conflict = operation["responses"]["409"]["content"]["application/problem+json"]
    assert conflict["schema"] == {"$ref": "#/components/schemas/TagNameConflictProblem"}
    properties = schemas["TagNameConflictProblem"]["properties"]
    assert properties["type"]["const"] == "/problems/name-conflict"
    assert properties["existing"]["$ref"] == "#/components/schemas/TagReference"


# ===========
# |   Get   |
# ===========


def test_get_returns_the_tag(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: GET /{resource}/{id} returns one record."""
    tag_id = add_tag(connection, dummy_user, "Dairy")
    response = client.get(f"{PATH}/{tag_id}")
    assert response.status_code == 200
    assert response.json() == expected_tag(tag_id, "Dairy")


@pytest.mark.usefixtures("dummy_user")
def test_get_returns_not_found_problem_for_another_users_tag(
    client: TestClient, alice: World
) -> None:
    """DESIGN.md Status Codes: 404 for not found, including another user's records."""
    response = client.get(f"{PATH}/{alice.tag}")
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


@pytest.mark.usefixtures("dummy_user")
def test_get_returns_not_found_problem_for_a_malformed_id(
    client: TestClient,
) -> None:
    """DESIGN.md Status Codes: 404 for a malformed id in the path."""
    response = client.get(f"{PATH}/not-an-id")
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


# ==============
# |   Update   |
# ==============


def test_update_returns_the_renamed_tag(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: PUT /{resource}/{id} updates the entire record."""
    tag_id = add_tag(connection, dummy_user, "Dairy")
    response = put_tag(client, tag_id, {"name": "Dairy Free"})
    assert response.status_code == 200
    assert response.json() == expected_tag(tag_id, "Dairy Free")


@pytest.mark.parametrize("name", ["Dairy", "DAIRY"])
def test_update_accepts_the_tags_own_name_in_any_case(
    client: TestClient, connection: Connection, name: str, dummy_user: UUID
) -> None:
    """DESIGN.md Archiving and Deleting: names are unique per user, ignoring case, so a
    record may keep its own name in any case.
    """
    tag_id = add_tag(connection, dummy_user, "Dairy")
    response = put_tag(client, tag_id, {"name": name})
    assert response.status_code == 200
    assert response.json() == expected_tag(tag_id, name)


def test_update_returns_validation_problem_for_archived_at_in_the_body(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Conventions: a body with a field the endpoint doesn't declare is
    refused.
    """
    tag_id = add_tag(connection, dummy_user, "Dairy")
    body = {"name": "Dairy Free", "archivedAt": "2026-11-01T00:00:00Z"}
    response = put_tag(client, tag_id, body)
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/archivedAt"
    )


def test_update_returns_name_conflict_problem_for_another_tags_name(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Archiving and Deleting: tag names are unique per user, ignoring
    case.
    """
    organic_id = add_tag(connection, dummy_user, "Organic")
    tag_id = add_tag(connection, dummy_user, "Dairy")
    response = put_tag(client, tag_id, {"name": "organic"})
    problem_body = assert_problem(response, 409)
    assert problem_body == expected_name_conflict_problem(
        "tag", expected_tag(organic_id, "Organic")
    )


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_not_found_problem_for_another_users_tag(
    client: TestClient, alice: World
) -> None:
    """DESIGN.md Status Codes: 404 for not found, including another user's records."""
    response = put_tag(client, alice.tag, {"name": "Dairy Free"})
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_not_found_problem_for_a_malformed_id(
    client: TestClient,
) -> None:
    """DESIGN.md Status Codes: 404 for a malformed id in the path."""
    response = put_tag(client, "not-an-id", {"name": "Dairy Free"})
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


def test_update_documents_its_name_conflict_problem(client: TestClient) -> None:
    """DESIGN.md OpenAPI: each operation's response for a status references the schema
    of the problem type it can return.
    """
    operation = client.get("/openapi.json").json()["paths"][f"{PATH}/{{tagId}}"]
    conflict = operation["put"]["responses"]["409"]["content"]
    assert conflict == {
        "application/problem+json": {
            "schema": {"$ref": "#/components/schemas/TagNameConflictProblem"}
        }
    }


# ==============
# |   Delete   |
# ==============


def test_delete_removes_the_tag(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Archiving and Deleting: tags are deleted rather than archived."""
    tag_id = add_tag(connection, dummy_user, "Dairy")
    client.delete(f"{PATH}/{tag_id}")
    assert tags_count(connection, dummy_user) == 0


def test_delete_returns_no_content(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Status Codes: 204 for a successful delete."""
    tag_id = add_tag(connection, dummy_user, "Dairy")
    response = client.delete(f"{PATH}/{tag_id}")
    assert response.status_code == 204
    assert response.content == b""


@pytest.mark.usefixtures("dummy_user")
def test_delete_returns_not_found_problem_for_another_users_tag(
    client: TestClient, alice: World
) -> None:
    """DESIGN.md Status Codes: 404 for not found, including another user's records."""
    response = client.delete(f"{PATH}/{alice.tag}")
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


@pytest.mark.usefixtures("dummy_user")
def test_delete_returns_not_found_problem_for_a_malformed_id(
    client: TestClient,
) -> None:
    """DESIGN.md Status Codes: 404 for a malformed id in the path."""
    response = client.delete(f"{PATH}/not-an-id")
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM
