"""Tests for the ``/api/v1/tags`` endpoints."""

from typing import Any
from uuid import UUID

import httpx2
import pytest
from fastapi.testclient import TestClient
from problems import (
    NOT_FOUND_PROBLEM,
    assert_problem,
    body_validation_problem,
    expected_name_conflict_problem,
    parameter_validation_problem,
    without_error_details,
)
from records import World, add_item, add_item_category, add_tag, tag_item
from responses import response_parts
from sql import count, one
from sqlalchemy import Connection

from app.core.dummy_user import DUMMY_USER_ID

# ============================
# |   Helpers and fixtures   |
# ============================


PATH = "/api/v1/tags"
KEY = "5b0c3f3e-8f0a-4d55-9a6e-2f1d7c3b9e41"


def post_tag(client: TestClient, name: str, key: str | None = None) -> httpx2.Response:
    headers = {} if key is None else {"Idempotency-Key": key}
    return client.post(PATH, json={"name": name}, headers=headers)


def put_tag(
    client: TestClient, tag_id: UUID | str, body: dict[str, str]
) -> httpx2.Response:
    return client.put(f"{PATH}/{tag_id}", json=body)


def tag_id_named(connection: Connection, name: str) -> UUID:
    tag_id: UUID = one(
        connection,
        "SELECT id FROM tags WHERE user_id = :user AND name = :name",
        user=DUMMY_USER_ID,
        name=name,
    )
    return tag_id


def expected_tag(tag_id: UUID, name: str) -> dict[str, Any]:
    return {"id": str(tag_id), "name": name}


def tags_count(connection: Connection, user: UUID = DUMMY_USER_ID) -> int:
    return count(
        connection,
        "SELECT count(*) FROM tags WHERE user_id = :user",
        user=user,
    )


def item_tags_count(connection: Connection, item_id: UUID) -> int:
    return count(
        connection,
        "SELECT count(*) FROM item_tags WHERE item_id = :item_id",
        item_id=item_id,
    )


# ==============
# |   Create   |
# ==============


@pytest.mark.usefixtures("dummy_user")
def test_create_returns_the_new_tag_with_its_location(
    client: TestClient, connection: Connection
) -> None:
    response = post_tag(client, "Dairy")
    tag_id = tag_id_named(connection, "Dairy")
    assert response.status_code == 201
    assert response.headers["location"] == f"{PATH}/{tag_id}"
    assert response.json() == expected_tag(tag_id, "Dairy")


@pytest.mark.usefixtures("dummy_user")
def test_create_repeated_with_the_same_idempotency_key_replays_it(
    client: TestClient, connection: Connection
) -> None:
    first = post_tag(client, "Dairy", KEY)
    repeat = post_tag(client, "Dairy", KEY)
    assert response_parts(repeat) == response_parts(first)
    assert tags_count(connection) == 1


@pytest.mark.usefixtures("dummy_user")
def test_create_returns_name_conflict_problem_for_a_name_in_use_ignoring_case(
    client: TestClient, connection: Connection
) -> None:
    tag_id = add_tag(connection, DUMMY_USER_ID, "Dairy")
    response = post_tag(client, "DAIRY")
    problem_body = assert_problem(response, 409)
    assert problem_body == expected_name_conflict_problem(
        "tag", expected_tag(tag_id, "Dairy")
    )
    assert tags_count(connection) == 1


@pytest.mark.usefixtures("dummy_user")
def test_create_accepts_a_name_another_user_has(
    client: TestClient, connection: Connection, alice: World
) -> None:
    add_tag(connection, alice.user, "Organic")
    response = post_tag(client, "Organic")
    tag_id = tag_id_named(connection, "Organic")
    assert response.status_code == 201
    assert response.json() == expected_tag(tag_id, "Organic")


def test_create_documents_its_name_conflict_problem(client: TestClient) -> None:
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


@pytest.mark.usefixtures("dummy_user")
def test_get_returns_the_tag(client: TestClient, connection: Connection) -> None:
    tag_id = add_tag(connection, DUMMY_USER_ID, "Dairy")
    response = client.get(f"{PATH}/{tag_id}")
    assert response.status_code == 200
    assert response.json() == expected_tag(tag_id, "Dairy")


@pytest.mark.usefixtures("dummy_user")
def test_get_returns_not_found_problem_for_another_users_tag(
    client: TestClient, alice: World
) -> None:
    response = client.get(f"{PATH}/{alice.tag}")
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


@pytest.mark.usefixtures("dummy_user")
def test_get_returns_not_found_problem_for_a_malformed_id(
    client: TestClient,
) -> None:
    response = client.get(f"{PATH}/not-an-id")
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


# ============
# |   List   |
# ============


@pytest.mark.usefixtures("dummy_user")
def test_list_returns_the_users_tags_by_name(
    client: TestClient, connection: Connection, alice: World
) -> None:
    add_tag(connection, alice.user, "Bulk")
    organic = add_tag(connection, DUMMY_USER_ID, "Organic")
    bulk = add_tag(connection, DUMMY_USER_ID, "bulk")
    response = client.get(PATH)
    assert response.status_code == 200
    assert response.json() == {
        "data": [expected_tag(bulk, "bulk"), expected_tag(organic, "Organic")],
        "page": 1,
        "pageSize": 25,
        "totalItems": 2,
        "totalPages": 1,
    }


@pytest.mark.usefixtures("dummy_user")
def test_list_ignores_an_archived_parameter(
    client: TestClient, connection: Connection
) -> None:
    dairy = add_tag(connection, DUMMY_USER_ID, "Dairy")
    response = client.get(PATH, params={"archived": "true"})
    assert response.status_code == 200
    assert response.json() == {
        "data": [expected_tag(dairy, "Dairy")],
        "page": 1,
        "pageSize": 25,
        "totalItems": 1,
        "totalPages": 1,
    }


@pytest.mark.usefixtures("dummy_user")
def test_list_returns_the_page_of_matching_tags_asked_for(
    client: TestClient, connection: Connection
) -> None:
    add_tag(connection, DUMMY_USER_ID, "Bulk")
    add_tag(connection, DUMMY_USER_ID, "Dairy Free")
    add_tag(connection, DUMMY_USER_ID, "Sugar Free")
    gluten_free = add_tag(connection, DUMMY_USER_ID, "Gluten Free")
    response = client.get(PATH, params={"q": "free", "page": 2, "pageSize": 1})
    assert response.status_code == 200
    assert response.json() == {
        "data": [expected_tag(gluten_free, "Gluten Free")],
        "page": 2,
        "pageSize": 1,
        "totalItems": 3,
        "totalPages": 3,
    }


@pytest.mark.usefixtures("dummy_user")
def test_list_returns_validation_problem_for_a_sort_other_than_name(
    client: TestClient,
) -> None:
    response = client.get(PATH, params={"sort": "itemCategory"})
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == parameter_validation_problem("sort")


# ==============
# |   Update   |
# ==============


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_the_renamed_tag(
    client: TestClient, connection: Connection
) -> None:
    tag_id = add_tag(connection, DUMMY_USER_ID, "Dairy")
    response = put_tag(client, tag_id, {"name": "Dairy Free"})
    assert response.status_code == 200
    assert response.json() == expected_tag(tag_id, "Dairy Free")


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize("name", ["Dairy", "DAIRY"])
def test_update_accepts_the_tags_own_name_in_any_case(
    client: TestClient, connection: Connection, name: str
) -> None:
    tag_id = add_tag(connection, DUMMY_USER_ID, "Dairy")
    response = put_tag(client, tag_id, {"name": name})
    assert response.status_code == 200
    assert response.json() == expected_tag(tag_id, name)


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_validation_problem_for_archived_at_in_the_body(
    client: TestClient, connection: Connection
) -> None:
    tag_id = add_tag(connection, DUMMY_USER_ID, "Dairy")
    body = {"name": "Dairy Free", "archivedAt": "2026-11-01T00:00:00Z"}
    response = put_tag(client, tag_id, body)
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == body_validation_problem("/archivedAt")


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_name_conflict_problem_for_another_tags_name(
    client: TestClient, connection: Connection
) -> None:
    organic_id = add_tag(connection, DUMMY_USER_ID, "Organic")
    tag_id = add_tag(connection, DUMMY_USER_ID, "Dairy")
    response = put_tag(client, tag_id, {"name": "organic"})
    problem_body = assert_problem(response, 409)
    assert problem_body == expected_name_conflict_problem(
        "tag", expected_tag(organic_id, "Organic")
    )


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_not_found_problem_for_another_users_tag(
    client: TestClient, alice: World
) -> None:
    response = put_tag(client, alice.tag, {"name": "Dairy Free"})
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_not_found_problem_for_a_malformed_id(
    client: TestClient,
) -> None:
    response = put_tag(client, "not-an-id", {"name": "Dairy Free"})
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


def test_update_documents_its_name_conflict_problem(client: TestClient) -> None:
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


@pytest.mark.usefixtures("dummy_user")
def test_delete_removes_the_tag(client: TestClient, connection: Connection) -> None:
    tag_id = add_tag(connection, DUMMY_USER_ID, "Dairy")
    response = client.delete(f"{PATH}/{tag_id}")
    assert response.status_code == 204
    assert response.content == b""
    assert tags_count(connection) == 0


@pytest.mark.usefixtures("dummy_user")
def test_delete_removes_the_tag_from_its_items(
    client: TestClient, connection: Connection
) -> None:
    tag_id = add_tag(connection, DUMMY_USER_ID, "Dairy")
    item_category_id = add_item_category(connection, DUMMY_USER_ID, "Food & Drink")
    item_id = add_item(connection, DUMMY_USER_ID, item_category_id, "Milk")
    tag_item(connection, item_id, tag_id)
    response = client.delete(f"{PATH}/{tag_id}")
    assert response.status_code == 204
    assert item_tags_count(connection, item_id) == 0


@pytest.mark.usefixtures("dummy_user")
def test_delete_returns_not_found_problem_for_another_users_tag(
    client: TestClient, connection: Connection, alice: World
) -> None:
    response = client.delete(f"{PATH}/{alice.tag}")
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM
    assert tags_count(connection, alice.user) == 1


@pytest.mark.usefixtures("dummy_user")
def test_delete_returns_not_found_problem_for_a_malformed_id(
    client: TestClient,
) -> None:
    response = client.delete(f"{PATH}/not-an-id")
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM
