"""Tests for the ``/api/v1/item-categories`` endpoints."""

from datetime import datetime
from functools import partial
from typing import Any
from uuid import UUID, uuid4

import httpx2
import pytest
from fastapi.testclient import TestClient
from problems import (
    ARCHIVED_PROBLEM,
    NOT_FOUND_PROBLEM,
    assert_problem,
    body_validation_problem,
    expected_name_conflict_problem,
    invalid_reference_problem,
    parameter_validation_problem,
    without_error_details,
)
from records import (
    ARCHIVED_AT,
    ITEM_CATEGORIES,
    World,
    add_item_category,
    add_transaction_category,
    archive_item_category,
    archive_link,
    archive_transaction_category,
    item_category_link_rows,
    link,
    table_archive_time,
    table_id_named,
    table_rows_count,
)
from responses import expected_reference, response_parts, with_parsed_archive_time
from sql import transaction_time
from sqlalchemy import Connection

from app.core.dummy_user import DUMMY_USER_ID

# ============================
# |   Helpers and fixtures   |
# ============================


PATH = "/api/v1/item-categories"
KEY = "5b0c3f3e-8f0a-4d55-9a6e-2f1d7c3b9e41"
UNKNOWN_DETAIL = "There is no active transaction category with this id."


def post_category(
    client: TestClient, body: dict[str, Any], key: str | None = None
) -> httpx2.Response:
    headers = {} if key is None else {"Idempotency-Key": key}
    return client.post(PATH, json=body, headers=headers)


def put_category(
    client: TestClient, category_id: UUID | str, body: dict[str, Any]
) -> httpx2.Response:
    return client.put(f"{PATH}/{category_id}", json=body)


archive_time = partial(table_archive_time, ITEM_CATEGORIES)
category_id_named = partial(table_id_named, ITEM_CATEGORIES)
categories_count = partial(table_rows_count, ITEM_CATEGORIES)


def expected_category(
    category_id: UUID,
    name: str,
    transaction_categories: list[dict[str, Any]],
    archived_at: datetime | None = None,
) -> dict[str, Any]:
    return {
        "id": str(category_id),
        "name": name,
        "archivedAt": archived_at,
        "transactionCategories": transaction_categories,
    }


def expected_list_row(
    category_id: UUID, name: str, archived_at: datetime | None = None
) -> dict[str, Any]:
    return {"id": str(category_id), "name": name, "archivedAt": archived_at}


def unknown_reference_error(index: int) -> dict[str, str]:
    return {"detail": UNKNOWN_DETAIL, "pointer": f"/transactionCategoryIds/{index}"}


def invalid_transaction_category_id(
    connection: Connection, alice: World, reference: str
) -> UUID:
    match reference:
        case "another user's":
            return alice.category
        case "archived":
            return add_transaction_category(
                connection, DUMMY_USER_ID, "Old", archived=True
            )
        case _:
            return uuid4()


@pytest.fixture
def groceries(connection: Connection) -> UUID:
    return add_transaction_category(connection, DUMMY_USER_ID, "Groceries")


# ==============
# |   Create   |
# ==============


@pytest.mark.usefixtures("dummy_user")
def test_create_returns_the_new_category_with_its_transaction_categories(
    client: TestClient, connection: Connection, groceries: UUID
) -> None:
    salary = add_transaction_category(connection, DUMMY_USER_ID, "salary", "income")
    response = post_category(
        client,
        {"name": "Snacks", "transactionCategoryIds": [str(groceries), str(salary)]},
    )
    category_id = category_id_named(connection, "Snacks")
    assert response.status_code == 201
    assert response.headers["location"] == f"{PATH}/{category_id}"
    # Ordered by name ignoring case, so "Groceries" comes before "salary".
    assert response.json() == expected_category(
        category_id,
        "Snacks",
        [
            expected_reference(groceries, "Groceries"),
            expected_reference(salary, "salary"),
        ],
    )


@pytest.mark.usefixtures("dummy_user")
def test_create_repeated_with_the_same_idempotency_key_replays_it(
    client: TestClient, connection: Connection, groceries: UUID
) -> None:
    body = {"name": "Snacks", "transactionCategoryIds": [str(groceries)]}
    first = post_category(client, body, KEY)
    repeat = post_category(client, body, KEY)
    assert response_parts(repeat) == response_parts(first)
    assert categories_count(connection) == 1


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"transactionCategoryIds": []}, id="empty"),
        pytest.param({}, id="missing"),
    ],
)
def test_create_returns_validation_problem_without_a_transaction_category(
    client: TestClient, connection: Connection, body: dict[str, Any]
) -> None:
    response = post_category(client, {"name": "Snacks", **body})
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == body_validation_problem(
        "/transactionCategoryIds"
    )
    assert categories_count(connection) == 0


@pytest.mark.usefixtures("dummy_user")
def test_create_returns_validation_problem_pointing_at_a_repeated_id(
    client: TestClient, connection: Connection, groceries: UUID
) -> None:
    bills = add_transaction_category(connection, DUMMY_USER_ID, "Bills")
    ids = [str(groceries), str(bills), str(groceries)]
    response = post_category(client, {"name": "Snacks", "transactionCategoryIds": ids})
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == body_validation_problem(
        "/transactionCategoryIds/2"
    )
    assert categories_count(connection) == 0


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize("reference", ["unknown", "another user's", "archived"])
def test_create_returns_invalid_reference_problem_for_a_transaction_category(
    client: TestClient,
    connection: Connection,
    alice: World,
    groceries: UUID,
    reference: str,
) -> None:
    invalid_id = invalid_transaction_category_id(connection, alice, reference)
    response = post_category(
        client,
        {
            "name": "Snacks",
            "transactionCategoryIds": [str(groceries), str(invalid_id)],
        },
    )
    problem_body = assert_problem(response, 422)
    assert problem_body == invalid_reference_problem(unknown_reference_error(1))
    assert categories_count(connection) == 0


@pytest.mark.usefixtures("dummy_user")
def test_create_returns_invalid_reference_problem_even_if_the_name_is_in_use(
    client: TestClient, connection: Connection
) -> None:
    add_item_category(connection, DUMMY_USER_ID, "Snacks")
    response = post_category(
        client, {"name": "Snacks", "transactionCategoryIds": [str(uuid4())]}
    )
    problem_body = assert_problem(response, 422)
    assert problem_body == invalid_reference_problem(unknown_reference_error(0))


@pytest.mark.usefixtures("dummy_user")
def test_create_returns_name_conflict_problem_for_a_name_in_use_ignoring_case(
    client: TestClient, connection: Connection, groceries: UUID
) -> None:
    category_id = add_item_category(connection, DUMMY_USER_ID, "Snacks")
    response = post_category(
        client, {"name": "SNACKS", "transactionCategoryIds": [str(groceries)]}
    )
    problem_body = assert_problem(response, 409)
    assert problem_body == expected_name_conflict_problem(
        "item category", expected_reference(category_id, "Snacks")
    )
    assert categories_count(connection) == 1


@pytest.mark.usefixtures("dummy_user")
def test_create_returns_name_conflict_problem_for_an_archived_categorys_name(
    client: TestClient, connection: Connection, groceries: UUID
) -> None:
    category_id = add_item_category(connection, DUMMY_USER_ID, "Snacks", archived=True)
    archived_at = archive_time(connection, category_id)
    response = post_category(
        client, {"name": "Snacks", "transactionCategoryIds": [str(groceries)]}
    )
    problem_body = assert_problem(response, 409)
    existing = with_parsed_archive_time(problem_body["existing"])
    assert {**problem_body, "existing": existing} == expected_name_conflict_problem(
        "item category", expected_reference(category_id, "Snacks", archived_at)
    )


@pytest.mark.usefixtures("dummy_user")
def test_create_accepts_a_name_another_user_has(
    client: TestClient, connection: Connection, alice: World, groceries: UUID
) -> None:
    add_item_category(connection, alice.user, "Snacks")
    response = post_category(
        client, {"name": "Snacks", "transactionCategoryIds": [str(groceries)]}
    )
    category_id = category_id_named(connection, "Snacks")
    assert response.status_code == 201
    assert response.json() == expected_category(
        category_id, "Snacks", [expected_reference(groceries, "Groceries")]
    )


def test_create_documents_its_name_conflict_problem(client: TestClient) -> None:
    document = client.get("/openapi.json").json()
    operation = document["paths"][PATH]["post"]
    schemas = document["components"]["schemas"]
    conflict = operation["responses"]["409"]["content"]["application/problem+json"]
    assert conflict["schema"] == {
        "$ref": "#/components/schemas/ItemCategoryNameConflictProblem"
    }
    properties = schemas["ItemCategoryNameConflictProblem"]["properties"]
    assert properties["type"]["const"] == "/problems/name-conflict"
    assert (
        properties["existing"]["$ref"] == "#/components/schemas/ItemCategoryReference"
    )


# ===========
# |   Get   |
# ===========


@pytest.mark.usefixtures("dummy_user")
def test_get_returns_the_category_with_its_transaction_categories(
    client: TestClient, connection: Connection, groceries: UUID
) -> None:
    category_id = add_item_category(connection, DUMMY_USER_ID, "Snacks")
    link(connection, groceries, category_id)
    response = client.get(f"{PATH}/{category_id}")
    assert response.status_code == 200
    assert response.json() == expected_category(
        category_id, "Snacks", [expected_reference(groceries, "Groceries")]
    )


@pytest.mark.usefixtures("dummy_user")
def test_get_leaves_out_archived_transaction_categories_and_removed_links(
    client: TestClient, connection: Connection, groceries: UUID
) -> None:
    bills = add_transaction_category(connection, DUMMY_USER_ID, "Bills")
    category_id = add_item_category(connection, DUMMY_USER_ID, "Snacks")
    link(connection, groceries, category_id)
    link(connection, bills, category_id)
    archive_transaction_category(connection, groceries)
    archive_link(connection, bills, category_id)
    response = client.get(f"{PATH}/{category_id}")
    assert response.status_code == 200
    assert response.json() == expected_category(category_id, "Snacks", [])


@pytest.mark.usefixtures("dummy_user")
def test_get_returns_an_archived_category_with_its_transaction_categories(
    client: TestClient, connection: Connection, groceries: UUID
) -> None:
    category_id = add_item_category(connection, DUMMY_USER_ID, "Snacks")
    link(connection, groceries, category_id)
    archive_item_category(connection, category_id)
    archived_at = archive_time(connection, category_id)
    response = client.get(f"{PATH}/{category_id}")
    assert response.status_code == 200
    assert with_parsed_archive_time(response.json()) == expected_category(
        category_id,
        "Snacks",
        [expected_reference(groceries, "Groceries")],
        archived_at,
    )


@pytest.mark.usefixtures("dummy_user")
def test_get_returns_not_found_problem_for_another_users_category(
    client: TestClient, alice: World
) -> None:
    response = client.get(f"{PATH}/{alice.item_category}")
    assert assert_problem(response, 404) == NOT_FOUND_PROBLEM


@pytest.mark.usefixtures("dummy_user")
def test_get_returns_not_found_problem_for_a_malformed_id(client: TestClient) -> None:
    response = client.get(f"{PATH}/not-a-uuid")
    assert assert_problem(response, 404) == NOT_FOUND_PROBLEM


# ============
# |   List   |
# ============


@pytest.mark.usefixtures("dummy_user")
def test_list_returns_the_users_active_categories_by_name(
    client: TestClient, connection: Connection, alice: World, groceries: UUID
) -> None:
    add_item_category(connection, alice.user, "Drinks")
    snacks = add_item_category(connection, DUMMY_USER_ID, "Snacks")
    link(connection, groceries, snacks)
    drinks = add_item_category(connection, DUMMY_USER_ID, "drinks")
    add_item_category(connection, DUMMY_USER_ID, "Pantry", archived=True)
    response = client.get(PATH)
    assert response.status_code == 200
    assert response.json() == {
        "data": [
            expected_list_row(drinks, "drinks"),
            expected_list_row(snacks, "Snacks"),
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
    add_item_category(connection, DUMMY_USER_ID, "Snacks")
    pantry = add_item_category(connection, DUMMY_USER_ID, "Pantry", archived=True)
    archived_at = archive_time(connection, pantry)
    response = client.get(PATH, params={"archived": "true"})
    assert response.status_code == 200
    body = response.json()
    data = [with_parsed_archive_time(category) for category in body["data"]]
    assert {**body, "data": data} == {
        "data": [expected_list_row(pantry, "Pantry", archived_at)],
        "page": 1,
        "pageSize": 25,
        "totalItems": 1,
        "totalPages": 1,
    }


@pytest.mark.usefixtures("dummy_user")
def test_list_returns_the_page_of_matching_categories_asked_for(
    client: TestClient, connection: Connection
) -> None:
    add_item_category(connection, DUMMY_USER_ID, "Pantry")
    add_item_category(connection, DUMMY_USER_ID, "Car Parts")
    add_item_category(connection, DUMMY_USER_ID, "Pet Parts")
    home_parts = add_item_category(connection, DUMMY_USER_ID, "Home Parts")
    response = client.get(PATH, params={"q": "parts", "page": 2, "pageSize": 1})
    assert response.status_code == 200
    assert response.json() == {
        "data": [expected_list_row(home_parts, "Home Parts")],
        "page": 2,
        "pageSize": 1,
        "totalItems": 3,
        "totalPages": 3,
    }


@pytest.mark.usefixtures("dummy_user")
def test_list_returns_only_categories_linked_to_the_transaction_category_asked_for(
    client: TestClient, connection: Connection, groceries: UUID
) -> None:
    bills = add_transaction_category(connection, DUMMY_USER_ID, "Bills")
    snacks = add_item_category(connection, DUMMY_USER_ID, "Snacks")
    household = add_item_category(connection, DUMMY_USER_ID, "Household")
    pantry = add_item_category(connection, DUMMY_USER_ID, "Pantry")
    link(connection, groceries, snacks)
    link(connection, bills, household)
    link(connection, groceries, pantry)
    archive_link(connection, groceries, pantry)
    response = client.get(PATH, params={"transactionCategoryId": str(groceries)})
    assert response.status_code == 200
    assert response.json() == {
        "data": [expected_list_row(snacks, "Snacks")],
        "page": 1,
        "pageSize": 25,
        "totalItems": 1,
        "totalPages": 1,
    }


@pytest.mark.usefixtures("dummy_user")
def test_list_matches_links_whether_or_not_either_category_is_archived(
    client: TestClient, connection: Connection, groceries: UUID
) -> None:
    snacks = add_item_category(connection, DUMMY_USER_ID, "Snacks")
    pantry = add_item_category(connection, DUMMY_USER_ID, "Pantry")
    link(connection, groceries, snacks)
    link(connection, groceries, pantry)
    archive_item_category(connection, pantry)
    archive_transaction_category(connection, groceries)
    archived_at = archive_time(connection, pantry)
    response = client.get(
        PATH, params={"transactionCategoryId": str(groceries), "archived": "all"}
    )
    assert response.status_code == 200
    body = response.json()
    pantry_row, snacks_row = body["data"]
    data = [with_parsed_archive_time(pantry_row), snacks_row]
    assert {**body, "data": data} == {
        "data": [
            expected_list_row(pantry, "Pantry", archived_at),
            expected_list_row(snacks, "Snacks"),
        ],
        "page": 1,
        "pageSize": 25,
        "totalItems": 2,
        "totalPages": 1,
    }


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize("reference", ["unknown", "another user's"])
def test_list_returns_no_categories_for_a_transaction_category_the_user_lacks(
    client: TestClient,
    connection: Connection,
    alice: World,
    groceries: UUID,
    reference: str,
) -> None:
    snacks = add_item_category(connection, DUMMY_USER_ID, "Snacks")
    link(connection, groceries, snacks)
    transaction_category_id = invalid_transaction_category_id(
        connection, alice, reference
    )
    response = client.get(
        PATH,
        params={
            "transactionCategoryId": str(transaction_category_id),
            "archived": "all",
        },
    )
    assert response.status_code == 200
    assert response.json() == {
        "data": [],
        "page": 1,
        "pageSize": 25,
        "totalItems": 0,
        "totalPages": 0,
    }


@pytest.mark.usefixtures("dummy_user")
def test_list_returns_validation_problem_for_a_malformed_transaction_category_id(
    client: TestClient,
) -> None:
    response = client.get(PATH, params={"transactionCategoryId": "not-a-uuid"})
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == parameter_validation_problem(
        "transactionCategoryId"
    )


@pytest.mark.usefixtures("dummy_user")
def test_list_returns_validation_problem_for_a_transaction_category_id_sent_twice(
    client: TestClient,
) -> None:
    response = client.get(
        PATH,
        params=[
            ("transactionCategoryId", str(uuid4())),
            ("transactionCategoryId", str(uuid4())),
        ],
    )
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == parameter_validation_problem(
        "transactionCategoryId"
    )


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
def test_update_returns_the_renamed_category_with_its_new_transaction_categories(
    client: TestClient, connection: Connection, groceries: UUID
) -> None:
    bills = add_transaction_category(connection, DUMMY_USER_ID, "Bills")
    category_id = add_item_category(connection, DUMMY_USER_ID, "Snacks")
    link(connection, groceries, category_id)
    response = put_category(
        client,
        category_id,
        {"name": "Treats", "transactionCategoryIds": [str(bills)]},
    )
    assert response.status_code == 200
    assert response.json() == expected_category(
        category_id, "Treats", [expected_reference(bills, "Bills")]
    )


@pytest.mark.usefixtures("dummy_user")
def test_update_archives_removed_links_and_unarchives_re_added_ones(
    client: TestClient, connection: Connection, groceries: UUID
) -> None:
    bills = add_transaction_category(connection, DUMMY_USER_ID, "Bills")
    rent = add_transaction_category(connection, DUMMY_USER_ID, "Rent")
    category_id = add_item_category(connection, DUMMY_USER_ID, "Snacks")
    link(connection, groceries, category_id)
    link(connection, bills, category_id)
    archive_link(connection, bills, category_id)
    response = put_category(
        client,
        category_id,
        {"name": "Snacks", "transactionCategoryIds": [str(bills), str(rent)]},
    )
    assert response.status_code == 200
    assert item_category_link_rows(connection, category_id) == {
        (groceries, transaction_time(connection)),
        (bills, None),
        (rent, None),
    }


@pytest.mark.usefixtures("dummy_user")
def test_update_leaves_links_to_archived_transaction_categories_as_they_are(
    client: TestClient, connection: Connection, groceries: UUID
) -> None:
    bills = add_transaction_category(connection, DUMMY_USER_ID, "Bills")
    rent = add_transaction_category(connection, DUMMY_USER_ID, "Rent")
    category_id = add_item_category(connection, DUMMY_USER_ID, "Snacks")
    link(connection, groceries, category_id)
    link(connection, bills, category_id)
    link(connection, rent, category_id)
    archive_link(connection, rent, category_id)
    archive_transaction_category(connection, bills)
    archive_transaction_category(connection, rent)
    response = put_category(
        client,
        category_id,
        {"name": "Snacks", "transactionCategoryIds": [str(groceries)]},
    )
    assert response.status_code == 200
    assert response.json() == expected_category(
        category_id, "Snacks", [expected_reference(groceries, "Groceries")]
    )
    assert item_category_link_rows(connection, category_id) == {
        (groceries, None),
        (bills, None),
        (rent, ARCHIVED_AT),
    }


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize("name", ["Snacks", "SNACKS"])
def test_update_accepts_the_categorys_own_name_in_any_case(
    client: TestClient, connection: Connection, groceries: UUID, name: str
) -> None:
    category_id = add_item_category(connection, DUMMY_USER_ID, "Snacks")
    link(connection, groceries, category_id)
    response = put_category(
        client, category_id, {"name": name, "transactionCategoryIds": [str(groceries)]}
    )
    assert response.status_code == 200
    assert response.json() == expected_category(
        category_id, name, [expected_reference(groceries, "Groceries")]
    )


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_validation_problem_for_archived_at_in_the_body(
    client: TestClient, connection: Connection, groceries: UUID
) -> None:
    category_id = add_item_category(connection, DUMMY_USER_ID, "Snacks")
    body = {
        "name": "Snacks",
        "transactionCategoryIds": [str(groceries)],
        "archivedAt": "2026-11-01T00:00:00Z",
    }
    response = put_category(client, category_id, body)
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == body_validation_problem("/archivedAt")


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"transactionCategoryIds": []}, id="empty"),
        pytest.param({}, id="missing"),
    ],
)
def test_update_returns_validation_problem_without_a_transaction_category(
    client: TestClient, connection: Connection, body: dict[str, Any]
) -> None:
    category_id = add_item_category(connection, DUMMY_USER_ID, "Snacks")
    response = put_category(client, category_id, {"name": "Snacks", **body})
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == body_validation_problem(
        "/transactionCategoryIds"
    )


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_validation_problem_pointing_at_a_repeated_id(
    client: TestClient, connection: Connection, groceries: UUID
) -> None:
    bills = add_transaction_category(connection, DUMMY_USER_ID, "Bills")
    category_id = add_item_category(connection, DUMMY_USER_ID, "Snacks")
    ids = [str(groceries), str(bills), str(groceries)]
    response = put_category(
        client, category_id, {"name": "Snacks", "transactionCategoryIds": ids}
    )
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == body_validation_problem(
        "/transactionCategoryIds/2"
    )


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize("reference", ["unknown", "another user's", "archived"])
def test_update_returns_invalid_reference_problem_for_a_transaction_category(
    client: TestClient,
    connection: Connection,
    alice: World,
    groceries: UUID,
    reference: str,
) -> None:
    category_id = add_item_category(connection, DUMMY_USER_ID, "Snacks")
    link(connection, groceries, category_id)
    invalid_id = invalid_transaction_category_id(connection, alice, reference)
    response = put_category(
        client,
        category_id,
        {"name": "Treats", "transactionCategoryIds": [str(groceries), str(invalid_id)]},
    )
    problem_body = assert_problem(response, 422)
    assert problem_body == invalid_reference_problem(unknown_reference_error(1))
    assert item_category_link_rows(connection, category_id) == {(groceries, None)}


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_invalid_reference_problem_even_if_the_name_is_in_use(
    client: TestClient, connection: Connection
) -> None:
    add_item_category(connection, DUMMY_USER_ID, "Treats")
    category_id = add_item_category(connection, DUMMY_USER_ID, "Snacks")
    response = put_category(
        client,
        category_id,
        {"name": "Treats", "transactionCategoryIds": [str(uuid4())]},
    )
    problem_body = assert_problem(response, 422)
    assert problem_body == invalid_reference_problem(unknown_reference_error(0))


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_name_conflict_problem_for_another_categorys_name(
    client: TestClient, connection: Connection, groceries: UUID
) -> None:
    treats = add_item_category(connection, DUMMY_USER_ID, "Treats")
    category_id = add_item_category(connection, DUMMY_USER_ID, "Snacks")
    response = put_category(
        client,
        category_id,
        {"name": "treats", "transactionCategoryIds": [str(groceries)]},
    )
    problem_body = assert_problem(response, 409)
    assert problem_body == expected_name_conflict_problem(
        "item category", expected_reference(treats, "Treats")
    )


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_archived_problem_even_if_a_reference_is_invalid(
    client: TestClient, connection: Connection
) -> None:
    category_id = add_item_category(connection, DUMMY_USER_ID, "Snacks", archived=True)
    response = put_category(
        client,
        category_id,
        {"name": "Treats", "transactionCategoryIds": [str(uuid4())]},
    )
    problem_body = assert_problem(response, 409)
    assert problem_body == ARCHIVED_PROBLEM


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_archived_problem_even_if_the_name_is_in_use(
    client: TestClient, connection: Connection, groceries: UUID
) -> None:
    add_item_category(connection, DUMMY_USER_ID, "Treats")
    category_id = add_item_category(connection, DUMMY_USER_ID, "Snacks", archived=True)
    response = put_category(
        client,
        category_id,
        {"name": "Treats", "transactionCategoryIds": [str(groceries)]},
    )
    problem_body = assert_problem(response, 409)
    assert problem_body == ARCHIVED_PROBLEM


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_validation_problem_even_if_the_category_is_archived(
    client: TestClient, connection: Connection, groceries: UUID
) -> None:
    category_id = add_item_category(connection, DUMMY_USER_ID, "Snacks", archived=True)
    response = put_category(
        client, category_id, {"name": " ", "transactionCategoryIds": [str(groceries)]}
    )
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == body_validation_problem("/name")


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_not_found_problem_for_another_users_category(
    client: TestClient, alice: World, groceries: UUID
) -> None:
    response = put_category(
        client,
        alice.item_category,
        {"name": "Treats", "transactionCategoryIds": [str(groceries)]},
    )
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_not_found_problem_for_a_malformed_id(
    client: TestClient, groceries: UUID
) -> None:
    response = put_category(
        client,
        "not-an-id",
        {"name": "Treats", "transactionCategoryIds": [str(groceries)]},
    )
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


def test_update_documents_its_conflict_problems(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    conflict = paths[f"{PATH}/{{itemCategoryId}}"]["put"]["responses"]["409"]
    assert conflict["content"] == {
        "application/problem+json": {"schema": {"$ref": "#/components/schemas/Problem"}}
    }
