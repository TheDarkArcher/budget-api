"""Tests for the ``/api/v1/transaction-categories`` endpoints."""

from datetime import datetime
from functools import partial
from typing import Any
from uuid import UUID

import httpx2
import pytest
from constants import ARCHIVED_AT, IDEMPOTENCY_KEY
from fastapi.testclient import TestClient
from problems import (
    ARCHIVED_PROBLEM,
    IN_USE_ITEM_CATEGORY_PROBLEM,
    IN_USE_TRANSACTION_PROBLEM,
    NOT_FOUND_PROBLEM,
    assert_problem,
    expected_body_validation_problem,
    expected_name_conflict_problem,
    expected_parameter_validation_problem,
    expected_problem_content,
    with_parsed_existing_archive_time,
    without_error_details,
)
from records import (
    TRANSACTION_CATEGORIES,
    World,
    add_item_category,
    add_payee,
    add_transaction,
    add_transaction_category,
    archive_category_link,
    archive_item_category,
    link_categories,
    table_id_named,
    table_rows_count,
)
from responses import (
    expected_page,
    expected_reference,
    response_parts,
    with_parsed_archive_time,
)
from sql import transaction_time
from sqlalchemy import Connection

# ============================
# |   Helpers and fixtures   |
# ============================


PATH = "/api/v1/transaction-categories"


def post_category(
    client: TestClient, body: dict[str, Any], key: str | None = None
) -> httpx2.Response:
    headers = {} if key is None else {"Idempotency-Key": key}
    return client.post(PATH, json=body, headers=headers)


def put_category(
    client: TestClient, category_id: UUID | str, body: dict[str, str]
) -> httpx2.Response:
    return client.put(f"{PATH}/{category_id}", json=body)


category_id_named = partial(table_id_named, TRANSACTION_CATEGORIES)
categories_count = partial(table_rows_count, TRANSACTION_CATEGORIES)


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


def linked_category(connection: Connection, user: UUID) -> tuple[UUID, UUID]:
    category_id = add_transaction_category(connection, user, "Groceries")
    item_category_id = add_item_category(connection, user, "Food & Drink")
    link_categories(connection, category_id, item_category_id)
    return category_id, item_category_id


# ============
# |   List   |
# ============


def test_list_returns_rows_with_their_type(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Categories: transaction categories are either income or expense."""
    salary = add_transaction_category(connection, dummy_user, "Salary", "income")
    rent = add_transaction_category(connection, dummy_user, "Rent", "expense")
    response = client.get(PATH)
    assert response.status_code == 200
    assert response.json() == expected_page(
        [
            expected_category(rent, "Rent", "expense"),
            expected_category(salary, "Salary", "income"),
        ],
        total_items=2,
        total_pages=1,
    )


def test_list_leaves_out_another_users_categories(
    client: TestClient, connection: Connection, alice: World, dummy_user: UUID
) -> None:
    """DESIGN.md Users (Skeleton): each user only ever sees their own data."""
    add_transaction_category(connection, alice.user, "Gifts")
    salary = add_transaction_category(connection, dummy_user, "Salary", "income")
    response = client.get(PATH)
    assert response.status_code == 200
    assert response.json() == expected_page(
        [expected_category(salary, "Salary", "income")], total_items=1, total_pages=1
    )


@pytest.mark.parametrize("category_type", ["income", "expense"])
def test_list_returns_only_categories_of_the_type_asked_for(
    client: TestClient, connection: Connection, category_type: str, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: transaction categories take the filter ?type=."""
    salary = add_transaction_category(connection, dummy_user, "Salary", "income")
    rent = add_transaction_category(connection, dummy_user, "Rent", "expense")
    name, category_id = (
        ("Salary", salary) if category_type == "income" else ("Rent", rent)
    )
    response = client.get(PATH, params={"type": category_type})
    assert response.status_code == 200
    assert response.json() == expected_page(
        [expected_category(category_id, name, category_type)],
        total_items=1,
        total_pages=1,
    )


@pytest.mark.usefixtures("dummy_user")
def test_list_returns_validation_problem_for_a_type_other_than_income_or_expense(
    client: TestClient,
) -> None:
    """DESIGN.md Conventions: a query parameter's value must be within its allowed
    values.
    """
    response = client.get(PATH, params={"type": "transfer"})
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_parameter_validation_problem(
        "type"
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


def test_create_returns_created_with_the_categorys_location(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Status Codes: 201 for created, with a Location header holding the new
    record's path.
    """
    response = post_category(client, {"name": "Gifts", "type": "income"})
    category_id = category_id_named(connection, "Gifts", dummy_user)
    assert response.status_code == 201
    assert response.headers["location"] == f"{PATH}/{category_id}"


@pytest.mark.parametrize("category_type", ["income", "expense"])
def test_create_returns_the_new_category_with_its_type(
    client: TestClient, connection: Connection, category_type: str, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: a transaction category's type is set on create."""
    response = post_category(client, {"name": "Gifts", "type": category_type})
    category_id = category_id_named(connection, "Gifts", dummy_user)
    assert response.status_code == 201
    assert response.json() == expected_category(category_id, "Gifts", category_type)


@pytest.mark.usefixtures("dummy_user")
def test_create_repeated_with_the_same_idempotency_key_replays_it(
    client: TestClient,
) -> None:
    """DESIGN.md Conventions: a repeat with the same Idempotency-Key and request returns
    the original response.
    """
    body = {"name": "Gifts", "type": "expense"}
    first = post_category(client, body, IDEMPOTENCY_KEY)
    repeat = post_category(client, body, IDEMPOTENCY_KEY)
    assert response_parts(repeat) == response_parts(first)


def test_create_repeated_with_the_same_idempotency_key_creates_one_category(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Conventions: a repeat with the same Idempotency-Key and request creates
    no second record.
    """
    body = {"name": "Gifts", "type": "expense"}
    post_category(client, body, IDEMPOTENCY_KEY)
    post_category(client, body, IDEMPOTENCY_KEY)
    assert categories_count(connection, dummy_user) == 1


@pytest.mark.usefixtures("dummy_user")
def test_create_returns_validation_problem_for_a_type_other_than_income_or_expense(
    client: TestClient,
) -> None:
    """DESIGN.md Categories: transaction categories are either income or expense,
    checked first in HTTP handlers.
    """
    response = post_category(client, {"name": "Gifts", "type": "transfer"})
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/type"
    )


@pytest.mark.usefixtures("dummy_user")
def test_create_returns_validation_problem_without_a_type(client: TestClient) -> None:
    """DESIGN.md Lookup Resources: a transaction category's type is set on create."""
    response = post_category(client, {"name": "Gifts"})
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/type"
    )


def test_create_returns_name_conflict_problem_for_a_name_in_use_ignoring_case(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Archiving and Deleting: transaction category names are unique per user,
    ignoring case.
    """
    category_id = add_transaction_category(connection, dummy_user, "Gifts")
    response = post_category(client, {"name": "GIFTS", "type": "income"})
    problem_body = assert_problem(response, 409)
    assert problem_body == expected_name_conflict_problem(
        "transaction category", expected_reference(category_id, "Gifts")
    )


def test_create_returns_name_conflict_problem_for_an_archived_categorys_name(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Archiving and Deleting: name uniqueness includes archived records, so
    you unarchive rather than create a duplicate.
    """
    category_id = add_transaction_category(
        connection, dummy_user, "Gifts", archived=True
    )
    response = post_category(client, {"name": "Gifts", "type": "expense"})
    problem_body = with_parsed_existing_archive_time(assert_problem(response, 409))
    assert problem_body == expected_name_conflict_problem(
        "transaction category", expected_reference(category_id, "Gifts", ARCHIVED_AT)
    )


def test_create_accepts_a_name_another_user_has(
    client: TestClient, connection: Connection, alice: World, dummy_user: UUID
) -> None:
    """DESIGN.md Archiving and Deleting: names are unique per user."""
    add_transaction_category(connection, alice.user, "Gifts")
    response = post_category(client, {"name": "Gifts", "type": "expense"})
    category_id = category_id_named(connection, "Gifts", dummy_user)
    assert response.status_code == 201
    assert response.json() == expected_category(category_id, "Gifts", "expense")


def test_create_documents_its_name_conflict_problem(client: TestClient) -> None:
    """DESIGN.md OpenAPI: a problem type with extension members has a schema for each
    resource that returns it.
    """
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


def test_get_returns_the_category(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: GET /{resource}/{id} returns one record, archived or
    not.
    """
    category_id = add_transaction_category(connection, dummy_user, "Gifts")
    response = client.get(f"{PATH}/{category_id}")
    assert response.status_code == 200
    assert response.json() == expected_category(category_id, "Gifts", "expense")


def test_get_returns_an_archived_category_with_its_archive_time(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: GET /{resource}/{id} returns one record, archived or
    not, with its archivedAt.
    """
    category_id = add_transaction_category(
        connection, dummy_user, "Gifts", "income", archived=True
    )
    response = client.get(f"{PATH}/{category_id}")
    assert response.status_code == 200
    assert with_parsed_archive_time(response.json()) == expected_category(
        category_id, "Gifts", "income", ARCHIVED_AT
    )


@pytest.mark.usefixtures("dummy_user")
def test_get_returns_not_found_problem_for_another_users_category(
    client: TestClient, alice: World
) -> None:
    """DESIGN.md Status Codes: 404 for not found, including another user's records."""
    response = client.get(f"{PATH}/{alice.transaction_category}")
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


def test_update_returns_the_renamed_category_with_its_type_unchanged(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: PUT /{resource}/{id} updates the entire record."""
    category_id = add_transaction_category(connection, dummy_user, "Gifts", "income")
    response = put_category(client, category_id, {"name": "Presents"})
    assert response.status_code == 200
    assert response.json() == expected_category(category_id, "Presents", "income")


@pytest.mark.parametrize("name", ["Gifts", "GIFTS"])
def test_update_accepts_the_categorys_own_name_in_any_case(
    client: TestClient, connection: Connection, name: str, dummy_user: UUID
) -> None:
    """DESIGN.md Archiving and Deleting: names are unique per user, ignoring case, so a
    record may keep its own name in any case.
    """
    category_id = add_transaction_category(connection, dummy_user, "Gifts")
    response = put_category(client, category_id, {"name": name})
    assert response.status_code == 200
    assert response.json() == expected_category(category_id, name, "expense")


def test_update_returns_validation_problem_for_archived_at_in_the_body(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Conventions: a body with a field the endpoint doesn't declare is
    refused.
    """
    category_id = add_transaction_category(connection, dummy_user, "Gifts")
    body = {"name": "Presents", "archivedAt": "2026-11-01T00:00:00Z"}
    response = put_category(client, category_id, body)
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/archivedAt"
    )


@pytest.mark.parametrize("category_type", ["income", "expense"])
def test_update_returns_validation_problem_for_type_in_the_body(
    client: TestClient, connection: Connection, category_type: str, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: a transaction category's type isn't taken by a
    PUT.
    """
    category_id = add_transaction_category(connection, dummy_user, "Gifts")
    body = {"name": "Presents", "type": category_type}
    response = put_category(client, category_id, body)
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/type"
    )


def test_update_returns_name_conflict_problem_for_another_categorys_name(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Archiving and Deleting: transaction category names are unique per user,
    ignoring case.
    """
    salary_id = add_transaction_category(connection, dummy_user, "Salary", "income")
    category_id = add_transaction_category(connection, dummy_user, "Gifts")
    response = put_category(client, category_id, {"name": "salary"})
    problem_body = assert_problem(response, 409)
    assert problem_body == expected_name_conflict_problem(
        "transaction category", expected_reference(salary_id, "Salary")
    )


def test_update_returns_archived_problem_even_if_the_name_is_in_use(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Errors: editing an archived record comes before name conflicts in the
    error order.
    """
    add_transaction_category(connection, dummy_user, "Salary", "income")
    category_id = add_transaction_category(
        connection, dummy_user, "Gifts", archived=True
    )
    response = put_category(client, category_id, {"name": "Salary"})
    problem_body = assert_problem(response, 409)
    assert problem_body == ARCHIVED_PROBLEM


def test_update_returns_validation_problem_even_if_the_category_is_archived(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Errors: request validation comes before editing an archived record in
    the error order.
    """
    category_id = add_transaction_category(
        connection, dummy_user, "Gifts", archived=True
    )
    response = put_category(client, category_id, {"name": " "})
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/name"
    )


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_not_found_problem_for_another_users_category(
    client: TestClient, alice: World
) -> None:
    """DESIGN.md Status Codes: 404 for not found, including another user's records."""
    response = put_category(client, alice.transaction_category, {"name": "Presents"})
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_not_found_problem_for_a_malformed_id(
    client: TestClient,
) -> None:
    """DESIGN.md Status Codes: 404 for a malformed id in the path."""
    response = put_category(client, "not-an-id", {"name": "Presents"})
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


def test_update_documents_its_conflict_problems(client: TestClient) -> None:
    """DESIGN.md OpenAPI: a response that can return several problem types lists their
    schemas in a oneOf with a discriminator on type.
    """
    paths = client.get("/openapi.json").json()["paths"]
    conflict = paths[f"{PATH}/{{transactionCategoryId}}"]["put"]["responses"]["409"]
    assert conflict["content"] == expected_problem_content(
        ("/problems/archived", "ArchivedProblem"),
        ("/problems/name-conflict", "TransactionCategoryNameConflictProblem"),
    )


# ==============
# |   Delete   |
# ==============


def test_delete_removes_the_category(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: DELETE /{resource}/{id} deletes the record."""
    category_id = add_transaction_category(connection, dummy_user, "Gifts")
    client.delete(f"{PATH}/{category_id}")
    assert categories_count(connection, dummy_user) == 0


def test_delete_returns_no_content(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Status Codes: 204 for a successful delete."""
    category_id = add_transaction_category(connection, dummy_user, "Gifts")
    response = client.delete(f"{PATH}/{category_id}")
    assert response.status_code == 204
    assert response.content == b""


def test_delete_returns_in_use_transaction_problem_for_a_category_a_transaction_uses(
    client: TestClient, connection: Connection, groceries: UUID, dummy_user: UUID
) -> None:
    """DESIGN.md Archiving and Deleting: a record that is still referenced, such as by a
    transaction, cannot be deleted.
    """
    payee_id = add_payee(connection, dummy_user, "Supermarket")
    add_transaction(connection, dummy_user, groceries, payee_id)
    response = client.delete(f"{PATH}/{groceries}")
    problem_body = assert_problem(response, 409)
    assert problem_body == IN_USE_TRANSACTION_PROBLEM


def test_delete_returns_in_use_item_category_problem_for_an_active_link(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Archiving and Deleting: an active transaction category can't be deleted
    while it is linked to an active item category.
    """
    category_id, _ = linked_category(connection, dummy_user)
    response = client.delete(f"{PATH}/{category_id}")
    problem_body = assert_problem(response, 409)
    assert problem_body == IN_USE_ITEM_CATEGORY_PROBLEM


def test_delete_returns_in_use_transaction_problem_even_if_a_link_is_active(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Errors: /problems/in-use/transaction is used even when a transaction
    category is also linked to an active item category.
    """
    category_id, _ = linked_category(connection, dummy_user)
    payee_id = add_payee(connection, dummy_user, "Supermarket")
    add_transaction(connection, dummy_user, category_id, payee_id)
    response = client.delete(f"{PATH}/{category_id}")
    problem_body = assert_problem(response, 409)
    assert problem_body == IN_USE_TRANSACTION_PROBLEM


def test_delete_removes_a_category_whose_links_do_not_apply(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Archiving and Deleting: apart from an active link to an active item
    category, links don't block a delete.
    """
    category_id, item_category_id = linked_category(connection, dummy_user)
    archive_category_link(connection, category_id, item_category_id)
    other_item_category_id = add_item_category(connection, dummy_user, "Household")
    link_categories(connection, category_id, other_item_category_id)
    archive_item_category(connection, other_item_category_id)
    client.delete(f"{PATH}/{category_id}")
    assert categories_count(connection, dummy_user) == 0


@pytest.mark.usefixtures("dummy_user")
def test_delete_returns_not_found_problem_for_another_users_category(
    client: TestClient, alice: World
) -> None:
    """DESIGN.md Status Codes: 404 for not found, including another user's records."""
    response = client.delete(f"{PATH}/{alice.transaction_category}")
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


def test_delete_documents_its_in_use_problems(client: TestClient) -> None:
    """DESIGN.md OpenAPI: a response that can return several problem types lists their
    schemas in a oneOf with a discriminator on type.
    """
    paths = client.get("/openapi.json").json()["paths"]
    conflict = paths[f"{PATH}/{{transactionCategoryId}}"]["delete"]["responses"]["409"]
    assert conflict["content"] == expected_problem_content(
        ("/problems/in-use/transaction", "InUseTransactionProblem"),
        ("/problems/in-use/item-category", "InUseItemCategoryProblem"),
    )


# =============================
# |   Archive and unarchive   |
# =============================


def test_archive_returns_the_archived_category(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: POST /{resource}/{id}/archive returns the record."""
    category_id = add_transaction_category(connection, dummy_user, "Gifts", "income")
    response = client.post(f"{PATH}/{category_id}/archive")
    assert response.status_code == 200
    assert with_parsed_archive_time(response.json()) == expected_category(
        category_id, "Gifts", "income", transaction_time(connection)
    )


def test_archive_returns_an_archived_category_unchanged(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: archiving an archived record changes nothing."""
    category_id = add_transaction_category(
        connection, dummy_user, "Gifts", archived=True
    )
    response = client.post(f"{PATH}/{category_id}/archive")
    assert response.status_code == 200
    assert with_parsed_archive_time(response.json()) == expected_category(
        category_id, "Gifts", "expense", ARCHIVED_AT
    )


def test_unarchive_returns_the_active_category(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: POST /{resource}/{id}/unarchive returns the
    record.
    """
    category_id = add_transaction_category(
        connection, dummy_user, "Gifts", "income", archived=True
    )
    response = client.post(f"{PATH}/{category_id}/unarchive")
    assert response.status_code == 200
    assert response.json() == expected_category(category_id, "Gifts", "income")


def test_unarchive_returns_an_active_category_unchanged(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: unarchiving an active record changes nothing."""
    category_id = add_transaction_category(connection, dummy_user, "Gifts")
    response = client.post(f"{PATH}/{category_id}/unarchive")
    assert response.status_code == 200
    assert response.json() == expected_category(category_id, "Gifts", "expense")


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize("action", ["archive", "unarchive"])
def test_archive_actions_return_not_found_problem_for_another_users_category(
    client: TestClient, alice: World, action: str
) -> None:
    """DESIGN.md Status Codes: 404 for not found, including another user's records."""
    response = client.post(f"{PATH}/{alice.transaction_category}/{action}")
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize("action", ["archive", "unarchive"])
def test_archive_actions_return_not_found_problem_for_a_malformed_id(
    client: TestClient, action: str
) -> None:
    """DESIGN.md Status Codes: 404 for a malformed id in the path."""
    response = client.post(f"{PATH}/not-an-id/{action}")
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM
