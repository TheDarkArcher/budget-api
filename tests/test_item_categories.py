"""Tests for the ``/api/v1/item-categories`` endpoints."""

from datetime import datetime
from functools import partial
from typing import Any
from uuid import UUID, uuid4

import httpx2
import pytest
from constants import ARCHIVED_AT, IDEMPOTENCY_KEY
from fastapi.testclient import TestClient
from problems import (
    ARCHIVED_PROBLEM,
    IN_USE_ITEM_PROBLEM,
    NOT_FOUND_PROBLEM,
    assert_problem,
    expected_body_validation_problem,
    expected_invalid_reference_problem,
    expected_name_conflict_problem,
    expected_parameter_validation_problem,
    expected_problem_content,
    with_parsed_existing_archive_time,
    without_error_details,
)
from records import (
    ITEM_CATEGORIES,
    World,
    add_item,
    add_item_category,
    add_size,
    add_transaction_category,
    archive_category_link,
    archive_item_category,
    archive_transaction_category,
    link_categories,
    table_id_named,
    table_rows_count,
)
from responses import (
    expected_page,
    expected_reference,
    response_parts,
    with_parsed_archive_time,
    with_parsed_page_archive_times,
)
from sql import transaction_time
from sqlalchemy import Connection

# ============================
# |   Helpers and fixtures   |
# ============================


PATH = "/api/v1/item-categories"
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


def expected_item_category_list_row(
    category_id: UUID, name: str, archived_at: datetime | None = None
) -> dict[str, Any]:
    return {"id": str(category_id), "name": name, "archivedAt": archived_at}


def unknown_reference_error(index: int) -> dict[str, str]:
    return {"detail": UNKNOWN_DETAIL, "pointer": f"/transactionCategoryIds/{index}"}


def invalid_transaction_category_id(
    connection: Connection, user: UUID, alice: World, reference: str
) -> UUID:
    match reference:
        case "another user's":
            return alice.transaction_category
        case "archived":
            return add_transaction_category(connection, user, "Old", archived=True)
        case _:
            return uuid4()


@pytest.fixture
def archived_snacks(connection: Connection, snacks: UUID) -> UUID:
    archive_item_category(connection, snacks)
    return snacks


# ============
# |   List   |
# ============


def test_list_returns_rows_without_their_transaction_categories(
    client: TestClient, connection: Connection, groceries: UUID, snacks: UUID
) -> None:
    link_categories(connection, groceries, snacks)
    response = client.get(PATH)
    assert response.status_code == 200
    assert response.json() == expected_page(
        [expected_item_category_list_row(snacks, "Snacks")],
        total_items=1,
        total_pages=1,
    )


def test_list_leaves_out_another_users_categories(
    client: TestClient, connection: Connection, alice: World, snacks: UUID
) -> None:
    add_item_category(connection, alice.user, "Drinks")
    response = client.get(PATH)
    assert response.status_code == 200
    assert response.json() == expected_page(
        [expected_item_category_list_row(snacks, "Snacks")],
        total_items=1,
        total_pages=1,
    )


def test_list_returns_only_categories_linked_to_the_transaction_category_asked_for(
    client: TestClient,
    connection: Connection,
    groceries: UUID,
    snacks: UUID,
    dummy_user: UUID,
) -> None:
    bills = add_transaction_category(connection, dummy_user, "Bills")
    household = add_item_category(connection, dummy_user, "Household")
    pantry = add_item_category(connection, dummy_user, "Pantry")
    link_categories(connection, groceries, snacks)
    link_categories(connection, bills, household)
    link_categories(connection, groceries, pantry)
    archive_category_link(connection, groceries, pantry)
    response = client.get(PATH, params={"transactionCategoryId": str(groceries)})
    assert response.status_code == 200
    assert response.json() == expected_page(
        [expected_item_category_list_row(snacks, "Snacks")],
        total_items=1,
        total_pages=1,
    )


def test_list_matches_links_whether_or_not_either_category_is_archived(
    client: TestClient,
    connection: Connection,
    groceries: UUID,
    snacks: UUID,
    dummy_user: UUID,
) -> None:
    pantry = add_item_category(connection, dummy_user, "Pantry")
    link_categories(connection, groceries, snacks)
    link_categories(connection, groceries, pantry)
    archive_item_category(connection, pantry)
    archive_transaction_category(connection, groceries)
    response = client.get(
        PATH, params={"transactionCategoryId": str(groceries), "archived": "all"}
    )
    assert response.status_code == 200
    assert with_parsed_page_archive_times(response.json()) == expected_page(
        [
            expected_item_category_list_row(pantry, "Pantry", ARCHIVED_AT),
            expected_item_category_list_row(snacks, "Snacks"),
        ],
        total_items=2,
        total_pages=1,
    )


@pytest.mark.parametrize("reference", ["unknown", "another user's"])
def test_list_returns_no_categories_for_a_transaction_category_the_user_lacks(
    client: TestClient,
    connection: Connection,
    alice: World,
    groceries: UUID,
    snacks: UUID,
    reference: str,
    dummy_user: UUID,
) -> None:
    link_categories(connection, groceries, snacks)
    transaction_category_id = invalid_transaction_category_id(
        connection, dummy_user, alice, reference
    )
    response = client.get(
        PATH,
        params={
            "transactionCategoryId": str(transaction_category_id),
            "archived": "all",
        },
    )
    assert response.status_code == 200
    assert response.json() == expected_page([], total_items=0, total_pages=0)


@pytest.mark.usefixtures("dummy_user")
def test_list_returns_validation_problem_for_a_malformed_transaction_category_id(
    client: TestClient,
) -> None:
    response = client.get(PATH, params={"transactionCategoryId": "not-an-id"})
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_parameter_validation_problem(
        "transactionCategoryId"
    )


@pytest.mark.usefixtures("dummy_user")
def test_list_returns_validation_problem_for_a_sort_other_than_name(
    client: TestClient,
) -> None:
    response = client.get(PATH, params={"sort": "itemCategory"})
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_parameter_validation_problem(
        "sort"
    )


# ==============
# |   Create   |
# ==============


def test_create_returns_created_with_the_categorys_location(
    client: TestClient, connection: Connection, groceries: UUID, dummy_user: UUID
) -> None:
    response = post_category(
        client, {"name": "Snacks", "transactionCategoryIds": [str(groceries)]}
    )
    category_id = category_id_named(connection, "Snacks", dummy_user)
    assert response.status_code == 201
    assert response.headers["location"] == f"{PATH}/{category_id}"


def test_create_returns_the_new_category_with_its_transaction_categories(
    client: TestClient, connection: Connection, groceries: UUID, dummy_user: UUID
) -> None:
    response = post_category(
        client, {"name": "Snacks", "transactionCategoryIds": [str(groceries)]}
    )
    category_id = category_id_named(connection, "Snacks", dummy_user)
    assert response.status_code == 201
    assert response.json() == expected_category(
        category_id, "Snacks", [expected_reference(groceries, "Groceries")]
    )


def test_create_lists_its_transaction_categories_by_name_ignoring_case(
    client: TestClient, connection: Connection, groceries: UUID, dummy_user: UUID
) -> None:
    bills = add_transaction_category(connection, dummy_user, "bills")
    response = post_category(
        client,
        {"name": "Snacks", "transactionCategoryIds": [str(groceries), str(bills)]},
    )
    category_id = category_id_named(connection, "Snacks", dummy_user)
    assert response.status_code == 201
    # Sorted with case, "Groceries" would come before "bills".
    assert response.json() == expected_category(
        category_id,
        "Snacks",
        [
            expected_reference(bills, "bills"),
            expected_reference(groceries, "Groceries"),
        ],
    )


def test_create_repeated_with_the_same_idempotency_key_replays_it(
    client: TestClient, groceries: UUID
) -> None:
    body = {"name": "Snacks", "transactionCategoryIds": [str(groceries)]}
    first = post_category(client, body, IDEMPOTENCY_KEY)
    repeat = post_category(client, body, IDEMPOTENCY_KEY)
    assert response_parts(repeat) == response_parts(first)


def test_create_repeated_with_the_same_idempotency_key_creates_one_category(
    client: TestClient, connection: Connection, groceries: UUID, dummy_user: UUID
) -> None:
    body = {"name": "Snacks", "transactionCategoryIds": [str(groceries)]}
    post_category(client, body, IDEMPOTENCY_KEY)
    post_category(client, body, IDEMPOTENCY_KEY)
    assert categories_count(connection, dummy_user) == 1


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"transactionCategoryIds": []}, id="empty"),
        pytest.param({}, id="missing"),
    ],
)
@pytest.mark.usefixtures("dummy_user")
def test_create_returns_validation_problem_without_a_transaction_category(
    client: TestClient, body: dict[str, Any]
) -> None:
    response = post_category(client, {"name": "Snacks", **body})
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/transactionCategoryIds"
    )


def test_create_returns_validation_problem_pointing_at_a_repeated_id(
    client: TestClient, connection: Connection, groceries: UUID, dummy_user: UUID
) -> None:
    bills = add_transaction_category(connection, dummy_user, "Bills")
    ids = [str(groceries), str(bills), str(groceries)]
    response = post_category(client, {"name": "Snacks", "transactionCategoryIds": ids})
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/transactionCategoryIds/2"
    )


@pytest.mark.parametrize("reference", ["unknown", "another user's", "archived"])
def test_create_returns_invalid_reference_problem_for_a_transaction_category(
    client: TestClient,
    connection: Connection,
    alice: World,
    groceries: UUID,
    reference: str,
    dummy_user: UUID,
) -> None:
    invalid_id = invalid_transaction_category_id(
        connection, dummy_user, alice, reference
    )
    response = post_category(
        client,
        {
            "name": "Snacks",
            "transactionCategoryIds": [str(groceries), str(invalid_id)],
        },
    )
    problem_body = assert_problem(response, 422)
    assert problem_body == expected_invalid_reference_problem(
        unknown_reference_error(1)
    )


def test_create_returns_invalid_reference_problem_even_if_the_name_is_in_use(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    add_item_category(connection, dummy_user, "Treats")
    response = post_category(
        client, {"name": "Treats", "transactionCategoryIds": [str(uuid4())]}
    )
    problem_body = assert_problem(response, 422)
    assert problem_body == expected_invalid_reference_problem(
        unknown_reference_error(0)
    )


def test_create_returns_name_conflict_problem_for_a_name_in_use_ignoring_case(
    client: TestClient, connection: Connection, groceries: UUID, dummy_user: UUID
) -> None:
    treats = add_item_category(connection, dummy_user, "Treats")
    response = post_category(
        client, {"name": "TREATS", "transactionCategoryIds": [str(groceries)]}
    )
    problem_body = assert_problem(response, 409)
    assert problem_body == expected_name_conflict_problem(
        "item category", expected_reference(treats, "Treats")
    )


def test_create_returns_name_conflict_problem_for_an_archived_categorys_name(
    client: TestClient, connection: Connection, groceries: UUID, dummy_user: UUID
) -> None:
    treats = add_item_category(connection, dummy_user, "Treats", archived=True)
    response = post_category(
        client, {"name": "Treats", "transactionCategoryIds": [str(groceries)]}
    )
    problem_body = with_parsed_existing_archive_time(assert_problem(response, 409))
    assert problem_body == expected_name_conflict_problem(
        "item category", expected_reference(treats, "Treats", ARCHIVED_AT)
    )


def test_create_accepts_a_name_another_user_has(
    client: TestClient,
    connection: Connection,
    alice: World,
    groceries: UUID,
    dummy_user: UUID,
) -> None:
    add_item_category(connection, alice.user, "Treats")
    response = post_category(
        client, {"name": "Treats", "transactionCategoryIds": [str(groceries)]}
    )
    category_id = category_id_named(connection, "Treats", dummy_user)
    assert response.status_code == 201
    assert response.json() == expected_category(
        category_id, "Treats", [expected_reference(groceries, "Groceries")]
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


def test_get_returns_the_category_with_its_transaction_categories(
    client: TestClient, connection: Connection, groceries: UUID, snacks: UUID
) -> None:
    link_categories(connection, groceries, snacks)
    response = client.get(f"{PATH}/{snacks}")
    assert response.status_code == 200
    assert response.json() == expected_category(
        snacks, "Snacks", [expected_reference(groceries, "Groceries")]
    )


def test_get_leaves_out_links_to_archived_transaction_categories(
    client: TestClient, connection: Connection, groceries: UUID, snacks: UUID
) -> None:
    link_categories(connection, groceries, snacks)
    archive_transaction_category(connection, groceries)
    response = client.get(f"{PATH}/{snacks}")
    assert response.status_code == 200
    assert response.json() == expected_category(snacks, "Snacks", [])


def test_get_leaves_out_archived_links(
    client: TestClient,
    connection: Connection,
    groceries: UUID,
    snacks: UUID,
    dummy_user: UUID,
) -> None:
    bills = add_transaction_category(connection, dummy_user, "Bills")
    link_categories(connection, groceries, snacks)
    link_categories(connection, bills, snacks)
    archive_category_link(connection, bills, snacks)
    response = client.get(f"{PATH}/{snacks}")
    assert response.status_code == 200
    assert response.json() == expected_category(
        snacks, "Snacks", [expected_reference(groceries, "Groceries")]
    )


def test_get_returns_an_archived_category_with_its_transaction_categories(
    client: TestClient, connection: Connection, groceries: UUID, snacks: UUID
) -> None:
    link_categories(connection, groceries, snacks)
    archive_item_category(connection, snacks)
    response = client.get(f"{PATH}/{snacks}")
    assert response.status_code == 200
    assert with_parsed_archive_time(response.json()) == expected_category(
        snacks,
        "Snacks",
        [expected_reference(groceries, "Groceries")],
        ARCHIVED_AT,
    )


@pytest.mark.usefixtures("dummy_user")
def test_get_returns_not_found_problem_for_another_users_category(
    client: TestClient, alice: World
) -> None:
    response = client.get(f"{PATH}/{alice.item_category}")
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


@pytest.mark.usefixtures("dummy_user")
def test_get_returns_not_found_problem_for_a_malformed_id(client: TestClient) -> None:
    response = client.get(f"{PATH}/not-an-id")
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


# ==============
# |   Update   |
# ==============


def test_update_returns_the_renamed_category_with_its_new_transaction_categories(
    client: TestClient,
    connection: Connection,
    groceries: UUID,
    snacks: UUID,
    dummy_user: UUID,
) -> None:
    bills = add_transaction_category(connection, dummy_user, "Bills")
    link_categories(connection, groceries, snacks)
    response = put_category(
        client,
        snacks,
        {"name": "Treats", "transactionCategoryIds": [str(bills)]},
    )
    assert response.status_code == 200
    assert response.json() == expected_category(
        snacks, "Treats", [expected_reference(bills, "Bills")]
    )


def test_update_relinks_a_category_left_with_no_active_links(
    client: TestClient,
    connection: Connection,
    groceries: UUID,
    snacks: UUID,
    dummy_user: UUID,
) -> None:
    bills = add_transaction_category(connection, dummy_user, "Bills")
    link_categories(connection, groceries, snacks)
    archive_transaction_category(connection, groceries)
    response = put_category(
        client, snacks, {"name": "Snacks", "transactionCategoryIds": [str(bills)]}
    )
    assert response.status_code == 200
    assert response.json() == expected_category(
        snacks, "Snacks", [expected_reference(bills, "Bills")]
    )


def test_update_leaves_out_links_to_archived_transaction_categories(
    client: TestClient,
    connection: Connection,
    groceries: UUID,
    snacks: UUID,
    dummy_user: UUID,
) -> None:
    bills = add_transaction_category(connection, dummy_user, "Bills")
    rent = add_transaction_category(connection, dummy_user, "Rent")
    link_categories(connection, groceries, snacks)
    link_categories(connection, bills, snacks)
    link_categories(connection, rent, snacks)
    archive_category_link(connection, rent, snacks)
    archive_transaction_category(connection, bills)
    archive_transaction_category(connection, rent)
    response = put_category(
        client,
        snacks,
        {"name": "Snacks", "transactionCategoryIds": [str(groceries)]},
    )
    assert response.status_code == 200
    assert response.json() == expected_category(
        snacks, "Snacks", [expected_reference(groceries, "Groceries")]
    )


@pytest.mark.parametrize("name", ["Treats", "TREATS"])
def test_update_accepts_the_categorys_own_name_in_any_case(
    client: TestClient,
    connection: Connection,
    groceries: UUID,
    name: str,
    dummy_user: UUID,
) -> None:
    treats = add_item_category(connection, dummy_user, "Treats")
    link_categories(connection, groceries, treats)
    response = put_category(
        client, treats, {"name": name, "transactionCategoryIds": [str(groceries)]}
    )
    assert response.status_code == 200
    assert response.json() == expected_category(
        treats, name, [expected_reference(groceries, "Groceries")]
    )


def test_update_returns_validation_problem_for_archived_at_in_the_body(
    client: TestClient, groceries: UUID, snacks: UUID
) -> None:
    body = {
        "name": "Snacks",
        "transactionCategoryIds": [str(groceries)],
        "archivedAt": "2026-11-01T00:00:00Z",
    }
    response = put_category(client, snacks, body)
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/archivedAt"
    )


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({"transactionCategoryIds": []}, id="empty"),
        pytest.param({}, id="missing"),
    ],
)
def test_update_returns_validation_problem_without_a_transaction_category(
    client: TestClient, body: dict[str, Any], snacks: UUID
) -> None:
    response = put_category(client, snacks, {"name": "Snacks", **body})
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/transactionCategoryIds"
    )


def test_update_returns_validation_problem_pointing_at_a_repeated_id(
    client: TestClient,
    connection: Connection,
    groceries: UUID,
    snacks: UUID,
    dummy_user: UUID,
) -> None:
    bills = add_transaction_category(connection, dummy_user, "Bills")
    ids = [str(groceries), str(bills), str(groceries)]
    response = put_category(
        client, snacks, {"name": "Snacks", "transactionCategoryIds": ids}
    )
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/transactionCategoryIds/2"
    )


@pytest.mark.parametrize("reference", ["unknown", "another user's", "archived"])
def test_update_returns_invalid_reference_problem_for_a_transaction_category(
    client: TestClient,
    connection: Connection,
    alice: World,
    groceries: UUID,
    reference: str,
    snacks: UUID,
    dummy_user: UUID,
) -> None:
    link_categories(connection, groceries, snacks)
    invalid_id = invalid_transaction_category_id(
        connection, dummy_user, alice, reference
    )
    response = put_category(
        client,
        snacks,
        {"name": "Treats", "transactionCategoryIds": [str(groceries), str(invalid_id)]},
    )
    problem_body = assert_problem(response, 422)
    assert problem_body == expected_invalid_reference_problem(
        unknown_reference_error(1)
    )


def test_update_returns_invalid_reference_problem_even_if_the_name_is_in_use(
    client: TestClient, connection: Connection, snacks: UUID, dummy_user: UUID
) -> None:
    add_item_category(connection, dummy_user, "Treats")
    response = put_category(
        client,
        snacks,
        {"name": "Treats", "transactionCategoryIds": [str(uuid4())]},
    )
    problem_body = assert_problem(response, 422)
    assert problem_body == expected_invalid_reference_problem(
        unknown_reference_error(0)
    )


def test_update_returns_name_conflict_problem_for_another_categorys_name(
    client: TestClient,
    connection: Connection,
    groceries: UUID,
    snacks: UUID,
    dummy_user: UUID,
) -> None:
    treats = add_item_category(connection, dummy_user, "Treats")
    response = put_category(
        client,
        snacks,
        {"name": "treats", "transactionCategoryIds": [str(groceries)]},
    )
    problem_body = assert_problem(response, 409)
    assert problem_body == expected_name_conflict_problem(
        "item category", expected_reference(treats, "Treats")
    )


def test_update_returns_archived_problem_even_if_a_reference_is_invalid(
    client: TestClient, archived_snacks: UUID
) -> None:
    response = put_category(
        client,
        archived_snacks,
        {"name": "Treats", "transactionCategoryIds": [str(uuid4())]},
    )
    problem_body = assert_problem(response, 409)
    assert problem_body == ARCHIVED_PROBLEM


def test_update_returns_archived_problem_even_if_the_name_is_in_use(
    client: TestClient,
    connection: Connection,
    groceries: UUID,
    archived_snacks: UUID,
    dummy_user: UUID,
) -> None:
    add_item_category(connection, dummy_user, "Treats")
    response = put_category(
        client,
        archived_snacks,
        {"name": "Treats", "transactionCategoryIds": [str(groceries)]},
    )
    problem_body = assert_problem(response, 409)
    assert problem_body == ARCHIVED_PROBLEM


def test_update_returns_validation_problem_even_if_the_category_is_archived(
    client: TestClient, groceries: UUID, archived_snacks: UUID
) -> None:
    response = put_category(
        client,
        archived_snacks,
        {"name": " ", "transactionCategoryIds": [str(groceries)]},
    )
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/name"
    )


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
    assert conflict["content"] == expected_problem_content(
        ("/problems/archived", "ArchivedProblem"),
        ("/problems/name-conflict", "ItemCategoryNameConflictProblem"),
    )


# ==============
# |   Delete   |
# ==============


def test_delete_removes_the_category(
    client: TestClient, connection: Connection, snacks: UUID, dummy_user: UUID
) -> None:
    client.delete(f"{PATH}/{snacks}")
    assert categories_count(connection, dummy_user) == 0


def test_delete_returns_no_content(client: TestClient, snacks: UUID) -> None:
    response = client.delete(f"{PATH}/{snacks}")
    assert response.status_code == 204
    assert response.content == b""


@pytest.mark.parametrize(
    "archived", [pytest.param(False, id="active"), pytest.param(True, id="archived")]
)
def test_delete_returns_in_use_item_problem_for_a_category_an_item_uses(
    client: TestClient,
    connection: Connection,
    archived: bool,
    snacks: UUID,
    dummy_user: UUID,
) -> None:
    item_id = add_item(connection, dummy_user, snacks, "Crisps", archived=archived)
    add_size(connection, item_id, "150", "g", archived=archived)
    response = client.delete(f"{PATH}/{snacks}")
    problem_body = assert_problem(response, 409)
    assert problem_body == IN_USE_ITEM_PROBLEM


@pytest.mark.usefixtures("dummy_user")
def test_delete_returns_not_found_problem_for_another_users_category(
    client: TestClient, alice: World
) -> None:
    response = client.delete(f"{PATH}/{alice.item_category}")
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


@pytest.mark.usefixtures("dummy_user")
def test_delete_returns_not_found_problem_for_a_malformed_id(
    client: TestClient,
) -> None:
    response = client.delete(f"{PATH}/not-an-id")
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


def test_delete_documents_its_in_use_problem(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    conflict = paths[f"{PATH}/{{itemCategoryId}}"]["delete"]["responses"]["409"]
    assert conflict["content"] == expected_problem_content(
        ("/problems/in-use/item", "InUseItemProblem"),
    )


# =============================
# |   Archive and unarchive   |
# =============================


def test_archive_returns_the_archived_category_with_its_transaction_categories(
    client: TestClient, connection: Connection, groceries: UUID, snacks: UUID
) -> None:
    link_categories(connection, groceries, snacks)
    response = client.post(f"{PATH}/{snacks}/archive")
    assert response.status_code == 200
    assert with_parsed_archive_time(response.json()) == expected_category(
        snacks,
        "Snacks",
        [expected_reference(groceries, "Groceries")],
        transaction_time(connection),
    )


def test_archive_returns_an_archived_category_unchanged(
    client: TestClient, archived_snacks: UUID
) -> None:
    response = client.post(f"{PATH}/{archived_snacks}/archive")
    assert response.status_code == 200
    assert with_parsed_archive_time(response.json()) == expected_category(
        archived_snacks, "Snacks", [], ARCHIVED_AT
    )


def test_unarchive_returns_the_active_category_with_its_transaction_categories(
    client: TestClient, connection: Connection, groceries: UUID, snacks: UUID
) -> None:
    link_categories(connection, groceries, snacks)
    archive_item_category(connection, snacks)
    response = client.post(f"{PATH}/{snacks}/unarchive")
    assert response.status_code == 200
    assert response.json() == expected_category(
        snacks, "Snacks", [expected_reference(groceries, "Groceries")]
    )


def test_unarchive_returns_an_active_category_unchanged(
    client: TestClient, snacks: UUID
) -> None:
    response = client.post(f"{PATH}/{snacks}/unarchive")
    assert response.status_code == 200
    assert response.json() == expected_category(snacks, "Snacks", [])


def test_unarchive_accepts_a_category_with_no_active_links(
    client: TestClient, connection: Connection, groceries: UUID, snacks: UUID
) -> None:
    link_categories(connection, groceries, snacks)
    archive_transaction_category(connection, groceries)
    archive_item_category(connection, snacks)
    response = client.post(f"{PATH}/{snacks}/unarchive")
    assert response.status_code == 200
    assert response.json() == expected_category(snacks, "Snacks", [])


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize("action", ["archive", "unarchive"])
def test_archive_actions_return_not_found_problem_for_another_users_category(
    client: TestClient, alice: World, action: str
) -> None:
    response = client.post(f"{PATH}/{alice.item_category}/{action}")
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
