"""Tests for the ``/api/v1/transaction-categories`` endpoints."""

from datetime import datetime
from typing import Any
from uuid import UUID

import httpx2
import pytest
from fastapi.testclient import TestClient
from problems import (
    ARCHIVED_PROBLEM,
    IN_USE_ITEM_CATEGORY_PROBLEM,
    IN_USE_TRANSACTION_PROBLEM,
    NOT_FOUND_PROBLEM,
    assert_problem,
    body_validation_problem,
    expected_name_conflict_problem,
    parameter_validation_problem,
    without_error_details,
)
from records import (
    World,
    add_item_category,
    add_payee,
    add_transaction,
    add_transaction_category,
    archive_item_category,
    archive_link,
    archive_transaction_category,
    link,
    transaction_category_link_rows,
)
from responses import response_parts, with_parsed_archive_time
from sql import count, one
from sqlalchemy import Connection

from app.core.dummy_user import DUMMY_USER_ID

# ============================
# |   Helpers and fixtures   |
# ============================


PATH = "/api/v1/transaction-categories"
KEY = "5b0c3f3e-8f0a-4d55-9a6e-2f1d7c3b9e41"


def post_category(
    client: TestClient, body: dict[str, Any], key: str | None = None
) -> httpx2.Response:
    headers = {} if key is None else {"Idempotency-Key": key}
    return client.post(PATH, json=body, headers=headers)


def put_category(
    client: TestClient, category_id: UUID | str, body: dict[str, str]
) -> httpx2.Response:
    return client.put(f"{PATH}/{category_id}", json=body)


def archive_time(connection: Connection, category_id: UUID) -> datetime:
    archived_at: datetime = one(
        connection,
        "SELECT archived_at FROM transaction_categories WHERE id = :category_id",
        category_id=category_id,
    )
    return archived_at


def category_id_named(connection: Connection, name: str) -> UUID:
    category_id: UUID = one(
        connection,
        "SELECT id FROM transaction_categories WHERE user_id = :user AND name = :name",
        user=DUMMY_USER_ID,
        name=name,
    )
    return category_id


def expected_category(
    category_id: UUID,
    name: str,
    category_type: str,
    archived_at: datetime | None = None,
) -> dict[str, Any]:
    return {
        "id": str(category_id),
        "name": name,
        "type": category_type,
        "archivedAt": archived_at,
    }


def linked_category(connection: Connection) -> tuple[UUID, UUID]:
    category_id = add_transaction_category(connection, DUMMY_USER_ID, "Groceries")
    item_category_id = add_item_category(connection, DUMMY_USER_ID, "Food & Drink")
    link(connection, category_id, item_category_id)
    return category_id, item_category_id


def categories_count(connection: Connection, user: UUID = DUMMY_USER_ID) -> int:
    return count(
        connection,
        "SELECT count(*) FROM transaction_categories WHERE user_id = :user",
        user=user,
    )


# ==============
# |   Create   |
# ==============


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize("category_type", ["income", "expense"])
def test_create_returns_the_new_category_with_its_type_and_location(
    client: TestClient, connection: Connection, category_type: str
) -> None:
    response = post_category(client, {"name": "Gifts", "type": category_type})
    category_id = category_id_named(connection, "Gifts")
    assert response.status_code == 201
    assert response.headers["location"] == f"{PATH}/{category_id}"
    assert response.json() == expected_category(category_id, "Gifts", category_type)


@pytest.mark.usefixtures("dummy_user")
def test_create_repeated_with_the_same_idempotency_key_replays_it(
    client: TestClient, connection: Connection
) -> None:
    body = {"name": "Gifts", "type": "expense"}
    first = post_category(client, body, KEY)
    repeat = post_category(client, body, KEY)
    assert response_parts(repeat) == response_parts(first)
    assert categories_count(connection) == 1


@pytest.mark.usefixtures("dummy_user")
def test_create_returns_validation_problem_for_a_type_other_than_income_or_expense(
    client: TestClient, connection: Connection
) -> None:
    response = post_category(client, {"name": "Gifts", "type": "transfer"})
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == body_validation_problem("/type")
    assert categories_count(connection) == 0


@pytest.mark.usefixtures("dummy_user")
def test_create_returns_validation_problem_without_a_type(
    client: TestClient, connection: Connection
) -> None:
    response = post_category(client, {"name": "Gifts"})
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == body_validation_problem("/type")
    assert categories_count(connection) == 0


@pytest.mark.usefixtures("dummy_user")
def test_create_returns_name_conflict_problem_for_a_name_in_use_ignoring_case(
    client: TestClient, connection: Connection
) -> None:
    category_id = add_transaction_category(connection, DUMMY_USER_ID, "Gifts")
    response = post_category(client, {"name": "GIFTS", "type": "income"})
    problem_body = assert_problem(response, 409)
    assert problem_body == expected_name_conflict_problem(
        "transaction category", expected_category(category_id, "Gifts", "expense")
    )
    assert categories_count(connection) == 1


@pytest.mark.usefixtures("dummy_user")
def test_create_returns_name_conflict_problem_for_an_archived_categorys_name(
    client: TestClient, connection: Connection
) -> None:
    category_id = add_transaction_category(
        connection, DUMMY_USER_ID, "Gifts", archived=True
    )
    archived_at = archive_time(connection, category_id)
    response = post_category(client, {"name": "Gifts", "type": "expense"})
    problem_body = assert_problem(response, 409)
    existing = with_parsed_archive_time(problem_body["existing"])
    assert {**problem_body, "existing": existing} == expected_name_conflict_problem(
        "transaction category",
        expected_category(category_id, "Gifts", "expense", archived_at),
    )


@pytest.mark.usefixtures("dummy_user")
def test_create_accepts_a_name_another_user_has(
    client: TestClient, connection: Connection, alice: World
) -> None:
    add_transaction_category(connection, alice.user, "Gifts")
    response = post_category(client, {"name": "Gifts", "type": "expense"})
    category_id = category_id_named(connection, "Gifts")
    assert response.status_code == 201
    assert response.json() == expected_category(category_id, "Gifts", "expense")


def test_create_documents_its_name_conflict_problem(client: TestClient) -> None:
    document = client.get("/openapi.json").json()
    operation = document["paths"][PATH]["post"]
    schemas = document["components"]["schemas"]
    conflict = operation["responses"]["409"]["content"]["application/problem+json"]
    assert conflict["schema"] == {
        "$ref": "#/components/schemas/TransactionCategoryNameConflictProblem"
    }
    properties = schemas["TransactionCategoryNameConflictProblem"]["properties"]
    assert properties["type"]["const"] == "/problems/name-conflict"
    assert (
        properties["existing"]["$ref"]
        == "#/components/schemas/TransactionCategoryReference"
    )


# ===========
# |   Get   |
# ===========


@pytest.mark.usefixtures("dummy_user")
def test_get_returns_the_category(client: TestClient, connection: Connection) -> None:
    category_id = add_transaction_category(connection, DUMMY_USER_ID, "Gifts")
    response = client.get(f"{PATH}/{category_id}")
    assert response.status_code == 200
    assert response.json() == expected_category(category_id, "Gifts", "expense")


@pytest.mark.usefixtures("dummy_user")
def test_get_returns_an_archived_category_with_its_archive_time(
    client: TestClient, connection: Connection
) -> None:
    category_id = add_transaction_category(
        connection, DUMMY_USER_ID, "Gifts", "income", archived=True
    )
    archived_at = archive_time(connection, category_id)
    response = client.get(f"{PATH}/{category_id}")
    assert response.status_code == 200
    assert with_parsed_archive_time(response.json()) == expected_category(
        category_id, "Gifts", "income", archived_at
    )


@pytest.mark.usefixtures("dummy_user")
def test_get_returns_not_found_problem_for_another_users_category(
    client: TestClient, alice: World
) -> None:
    response = client.get(f"{PATH}/{alice.category}")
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
def test_list_returns_the_users_active_categories_by_name(
    client: TestClient, connection: Connection, alice: World
) -> None:
    add_transaction_category(connection, alice.user, "Gifts")
    salary = add_transaction_category(connection, DUMMY_USER_ID, "Salary", "income")
    gifts = add_transaction_category(connection, DUMMY_USER_ID, "gifts")
    add_transaction_category(connection, DUMMY_USER_ID, "Bills", archived=True)
    response = client.get(PATH)
    assert response.status_code == 200
    assert response.json() == {
        "data": [
            expected_category(gifts, "gifts", "expense"),
            expected_category(salary, "Salary", "income"),
        ],
        "page": 1,
        "pageSize": 25,
        "totalItems": 2,
        "totalPages": 1,
    }


@pytest.mark.usefixtures("dummy_user")
def test_list_returns_only_archived_categories_when_asked_for(
    client: TestClient, connection: Connection
) -> None:
    add_transaction_category(connection, DUMMY_USER_ID, "Salary", "income")
    bills = add_transaction_category(connection, DUMMY_USER_ID, "Bills", archived=True)
    archived_at = archive_time(connection, bills)
    response = client.get(PATH, params={"archived": "true"})
    assert response.status_code == 200
    body = response.json()
    data = [with_parsed_archive_time(category) for category in body["data"]]
    assert {**body, "data": data} == {
        "data": [expected_category(bills, "Bills", "expense", archived_at)],
        "page": 1,
        "pageSize": 25,
        "totalItems": 1,
        "totalPages": 1,
    }


@pytest.mark.usefixtures("dummy_user")
def test_list_returns_the_page_of_matching_categories_asked_for(
    client: TestClient, connection: Connection
) -> None:
    add_transaction_category(connection, DUMMY_USER_ID, "Rent")
    add_transaction_category(connection, DUMMY_USER_ID, "Car Costs")
    add_transaction_category(connection, DUMMY_USER_ID, "Pet Costs")
    home_costs = add_transaction_category(connection, DUMMY_USER_ID, "Home Costs")
    response = client.get(PATH, params={"q": "costs", "page": 2, "pageSize": 1})
    assert response.status_code == 200
    assert response.json() == {
        "data": [expected_category(home_costs, "Home Costs", "expense")],
        "page": 2,
        "pageSize": 1,
        "totalItems": 3,
        "totalPages": 3,
    }


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize("category_type", ["income", "expense"])
def test_list_returns_only_categories_of_the_type_asked_for(
    client: TestClient, connection: Connection, category_type: str
) -> None:
    salary = add_transaction_category(connection, DUMMY_USER_ID, "Salary", "income")
    rent = add_transaction_category(connection, DUMMY_USER_ID, "Rent", "expense")
    name, category_id = (
        ("Salary", salary) if category_type == "income" else ("Rent", rent)
    )
    response = client.get(PATH, params={"type": category_type})
    assert response.status_code == 200
    assert response.json() == {
        "data": [expected_category(category_id, name, category_type)],
        "page": 1,
        "pageSize": 25,
        "totalItems": 1,
        "totalPages": 1,
    }


@pytest.mark.usefixtures("dummy_user")
def test_list_returns_validation_problem_for_a_type_other_than_income_or_expense(
    client: TestClient,
) -> None:
    response = client.get(PATH, params={"type": "transfer"})
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == parameter_validation_problem("type")


@pytest.mark.usefixtures("dummy_user")
def test_list_returns_validation_problem_for_a_type_sent_twice(
    client: TestClient,
) -> None:
    response = client.get(PATH, params=[("type", "income"), ("type", "expense")])
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == parameter_validation_problem("type")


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
def test_update_returns_the_renamed_category_with_its_type_unchanged(
    client: TestClient, connection: Connection
) -> None:
    category_id = add_transaction_category(connection, DUMMY_USER_ID, "Gifts", "income")
    response = put_category(client, category_id, {"name": "Presents"})
    assert response.status_code == 200
    assert response.json() == expected_category(category_id, "Presents", "income")


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize("name", ["Gifts", "GIFTS"])
def test_update_accepts_the_categorys_own_name_in_any_case(
    client: TestClient, connection: Connection, name: str
) -> None:
    category_id = add_transaction_category(connection, DUMMY_USER_ID, "Gifts")
    response = put_category(client, category_id, {"name": name})
    assert response.status_code == 200
    assert response.json() == expected_category(category_id, name, "expense")


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_validation_problem_for_archived_at_in_the_body(
    client: TestClient, connection: Connection
) -> None:
    category_id = add_transaction_category(connection, DUMMY_USER_ID, "Gifts")
    body = {"name": "Presents", "archivedAt": "2026-11-01T00:00:00Z"}
    response = put_category(client, category_id, body)
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == body_validation_problem("/archivedAt")


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize("category_type", ["income", "expense"])
def test_update_returns_validation_problem_for_type_in_the_body(
    client: TestClient, connection: Connection, category_type: str
) -> None:
    category_id = add_transaction_category(connection, DUMMY_USER_ID, "Gifts")
    body = {"name": "Presents", "type": category_type}
    response = put_category(client, category_id, body)
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == body_validation_problem("/type")


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_name_conflict_problem_for_another_categorys_name(
    client: TestClient, connection: Connection
) -> None:
    salary_id = add_transaction_category(connection, DUMMY_USER_ID, "Salary", "income")
    category_id = add_transaction_category(connection, DUMMY_USER_ID, "Gifts")
    response = put_category(client, category_id, {"name": "salary"})
    problem_body = assert_problem(response, 409)
    assert problem_body == expected_name_conflict_problem(
        "transaction category", expected_category(salary_id, "Salary", "income")
    )


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_archived_problem_even_if_the_name_is_in_use(
    client: TestClient, connection: Connection
) -> None:
    add_transaction_category(connection, DUMMY_USER_ID, "Salary", "income")
    category_id = add_transaction_category(
        connection, DUMMY_USER_ID, "Gifts", archived=True
    )
    response = put_category(client, category_id, {"name": "Salary"})
    problem_body = assert_problem(response, 409)
    assert problem_body == ARCHIVED_PROBLEM


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_validation_problem_even_if_the_category_is_archived(
    client: TestClient, connection: Connection
) -> None:
    category_id = add_transaction_category(
        connection, DUMMY_USER_ID, "Gifts", archived=True
    )
    response = put_category(client, category_id, {"name": " "})
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == body_validation_problem("/name")


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_not_found_problem_for_another_users_category(
    client: TestClient, alice: World
) -> None:
    response = put_category(client, alice.category, {"name": "Presents"})
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_not_found_problem_for_a_malformed_id(
    client: TestClient,
) -> None:
    response = put_category(client, "not-an-id", {"name": "Presents"})
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


def test_update_documents_its_conflict_problems(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    conflict = paths[f"{PATH}/{{transactionCategoryId}}"]["put"]["responses"]["409"]
    assert conflict["content"] == {
        "application/problem+json": {"schema": {"$ref": "#/components/schemas/Problem"}}
    }


# =============================
# |   Archive and unarchive   |
# =============================


@pytest.mark.usefixtures("dummy_user")
def test_archive_returns_the_archived_category(
    client: TestClient, connection: Connection
) -> None:
    category_id = add_transaction_category(connection, DUMMY_USER_ID, "Gifts", "income")
    response = client.post(f"{PATH}/{category_id}/archive")
    assert response.status_code == 200
    assert with_parsed_archive_time(response.json()) == expected_category(
        category_id, "Gifts", "income", archive_time(connection, category_id)
    )


@pytest.mark.usefixtures("dummy_user")
def test_archive_returns_an_archived_category_unchanged(
    client: TestClient, connection: Connection
) -> None:
    category_id = add_transaction_category(
        connection, DUMMY_USER_ID, "Gifts", archived=True
    )
    archived_at = archive_time(connection, category_id)
    response = client.post(f"{PATH}/{category_id}/archive")
    assert response.status_code == 200
    assert with_parsed_archive_time(response.json()) == expected_category(
        category_id, "Gifts", "expense", archived_at
    )
    assert archive_time(connection, category_id) == archived_at


@pytest.mark.usefixtures("dummy_user")
def test_unarchive_returns_the_active_category(
    client: TestClient, connection: Connection
) -> None:
    category_id = add_transaction_category(
        connection, DUMMY_USER_ID, "Gifts", "income", archived=True
    )
    response = client.post(f"{PATH}/{category_id}/unarchive")
    assert response.status_code == 200
    assert response.json() == expected_category(category_id, "Gifts", "income")


@pytest.mark.usefixtures("dummy_user")
def test_unarchive_returns_an_active_category_unchanged(
    client: TestClient, connection: Connection
) -> None:
    category_id = add_transaction_category(connection, DUMMY_USER_ID, "Gifts")
    response = client.post(f"{PATH}/{category_id}/unarchive")
    assert response.status_code == 200
    assert response.json() == expected_category(category_id, "Gifts", "expense")


@pytest.mark.usefixtures("dummy_user")
def test_archive_and_unarchive_leave_the_categorys_links_unchanged(
    client: TestClient, connection: Connection
) -> None:
    category_id = add_transaction_category(connection, DUMMY_USER_ID, "Groceries")
    food = add_item_category(connection, DUMMY_USER_ID, "Food & Drink")
    household = add_item_category(connection, DUMMY_USER_ID, "Household")
    link(connection, category_id, food)
    link(connection, category_id, household)
    expected_links = {(food, None), (household, None)}
    assert client.post(f"{PATH}/{category_id}/archive").status_code == 200
    assert transaction_category_link_rows(connection, category_id) == expected_links
    assert client.post(f"{PATH}/{category_id}/unarchive").status_code == 200
    assert transaction_category_link_rows(connection, category_id) == expected_links


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize("action", ["archive", "unarchive"])
def test_archive_actions_return_not_found_problem_for_another_users_category(
    client: TestClient, alice: World, action: str
) -> None:
    response = client.post(f"{PATH}/{alice.category}/{action}")
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize("action", ["archive", "unarchive"])
def test_archive_actions_return_not_found_problem_for_a_malformed_id(
    client: TestClient, action: str
) -> None:
    response = client.post(f"{PATH}/not-an-id/{action}")
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


# ==============
# |   Delete   |
# ==============


@pytest.mark.usefixtures("dummy_user")
def test_delete_removes_the_category(
    client: TestClient, connection: Connection
) -> None:
    category_id = add_transaction_category(connection, DUMMY_USER_ID, "Gifts")
    response = client.delete(f"{PATH}/{category_id}")
    assert response.status_code == 204
    assert response.content == b""
    assert categories_count(connection) == 0


@pytest.mark.usefixtures("dummy_user")
def test_delete_returns_in_use_transaction_problem_for_a_category_a_transaction_uses(
    client: TestClient, connection: Connection
) -> None:
    category_id = add_transaction_category(connection, DUMMY_USER_ID, "Groceries")
    payee_id = add_payee(connection, DUMMY_USER_ID, "Supermarket")
    add_transaction(connection, DUMMY_USER_ID, category_id, payee_id)
    response = client.delete(f"{PATH}/{category_id}")
    problem_body = assert_problem(response, 409)
    assert problem_body == IN_USE_TRANSACTION_PROBLEM
    assert categories_count(connection) == 1


@pytest.mark.usefixtures("dummy_user")
def test_delete_returns_in_use_item_category_problem_for_an_active_link(
    client: TestClient, connection: Connection
) -> None:
    category_id, item_category_id = linked_category(connection)
    response = client.delete(f"{PATH}/{category_id}")
    problem_body = assert_problem(response, 409)
    assert problem_body == IN_USE_ITEM_CATEGORY_PROBLEM
    assert transaction_category_link_rows(connection, category_id) == {
        (item_category_id, None)
    }


@pytest.mark.usefixtures("dummy_user")
def test_delete_returns_in_use_transaction_problem_even_if_a_link_is_active(
    client: TestClient, connection: Connection
) -> None:
    category_id, _ = linked_category(connection)
    payee_id = add_payee(connection, DUMMY_USER_ID, "Supermarket")
    add_transaction(connection, DUMMY_USER_ID, category_id, payee_id)
    response = client.delete(f"{PATH}/{category_id}")
    problem_body = assert_problem(response, 409)
    assert problem_body == IN_USE_TRANSACTION_PROBLEM


@pytest.mark.usefixtures("dummy_user")
def test_delete_removes_an_archived_category_and_its_links(
    client: TestClient, connection: Connection
) -> None:
    category_id, _ = linked_category(connection)
    archive_transaction_category(connection, category_id)
    response = client.delete(f"{PATH}/{category_id}")
    assert response.status_code == 204
    assert categories_count(connection) == 0
    assert transaction_category_link_rows(connection, category_id) == set()


@pytest.mark.usefixtures("dummy_user")
def test_delete_removes_a_category_linked_only_to_archived_item_categories(
    client: TestClient, connection: Connection
) -> None:
    category_id, item_category_id = linked_category(connection)
    archive_item_category(connection, item_category_id)
    response = client.delete(f"{PATH}/{category_id}")
    assert response.status_code == 204
    assert categories_count(connection) == 0
    assert transaction_category_link_rows(connection, category_id) == set()


@pytest.mark.usefixtures("dummy_user")
def test_delete_removes_a_category_whose_links_are_archived(
    client: TestClient, connection: Connection
) -> None:
    category_id, item_category_id = linked_category(connection)
    archive_link(connection, category_id, item_category_id)
    response = client.delete(f"{PATH}/{category_id}")
    assert response.status_code == 204
    assert categories_count(connection) == 0
    assert transaction_category_link_rows(connection, category_id) == set()


@pytest.mark.usefixtures("dummy_user")
def test_delete_returns_not_found_problem_for_another_users_category(
    client: TestClient, connection: Connection, alice: World
) -> None:
    response = client.delete(f"{PATH}/{alice.category}")
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM
    assert categories_count(connection, alice.user) == 1


@pytest.mark.usefixtures("dummy_user")
def test_delete_returns_not_found_problem_for_a_malformed_id(
    client: TestClient,
) -> None:
    response = client.delete(f"{PATH}/not-an-id")
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


def test_delete_documents_its_in_use_problems(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    conflict = paths[f"{PATH}/{{transactionCategoryId}}"]["delete"]["responses"]["409"]
    assert conflict["content"] == {
        "application/problem+json": {"schema": {"$ref": "#/components/schemas/Problem"}}
    }
