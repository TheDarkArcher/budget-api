"""Tests for the ``/api/v1/payees`` endpoints."""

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
    PAYEES,
    World,
    add_payee,
    add_transaction,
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


PATH = "/api/v1/payees"


def post_payee(
    client: TestClient, name: str, key: str | None = None
) -> httpx2.Response:
    headers = {} if key is None else {"Idempotency-Key": key}
    return client.post(PATH, json={"name": name}, headers=headers)


def put_payee(
    client: TestClient, payee_id: UUID | str, body: dict[str, str]
) -> httpx2.Response:
    return client.put(f"{PATH}/{payee_id}", json=body)


payee_id_named = partial(table_id_named, PAYEES)
payees_count = partial(table_rows_count, PAYEES)


def expected_payee(
    payee_id: UUID, name: str, archived_at: datetime | None = None
) -> dict[str, Any]:
    return {"id": str(payee_id), "name": name, "archivedAt": archived_at}


# ============
# |   List   |
# ============


def test_list_returns_rows_as_whole_payees(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: every record except a tag has an archivedAt field."""
    supermarket = add_payee(connection, dummy_user, "Supermarket")
    response = client.get(PATH)
    assert response.status_code == 200
    assert response.json() == expected_page(
        [expected_payee(supermarket, "Supermarket")], total_items=1, total_pages=1
    )


def test_list_leaves_out_another_users_payees(
    client: TestClient, connection: Connection, alice: World, dummy_user: UUID
) -> None:
    """DESIGN.md Users (Skeleton): each user only ever sees their own data."""
    add_payee(connection, alice.user, "Bakery")
    supermarket = add_payee(connection, dummy_user, "Supermarket")
    response = client.get(PATH)
    assert response.status_code == 200
    assert response.json() == expected_page(
        [expected_payee(supermarket, "Supermarket")], total_items=1, total_pages=1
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


def test_create_returns_created_with_the_payees_location(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Status Codes: 201 for created, with a Location header holding the new
    record's path.
    """
    response = post_payee(client, "Corner Store")
    payee_id = payee_id_named(connection, "Corner Store", dummy_user)
    assert response.status_code == 201
    assert response.headers["location"] == f"{PATH}/{payee_id}"


def test_create_returns_the_new_payee(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: every record except a tag has an archivedAt field,
    null while the record is active.
    """
    response = post_payee(client, "Corner Store")
    payee_id = payee_id_named(connection, "Corner Store", dummy_user)
    assert response.status_code == 201
    assert response.json() == expected_payee(payee_id, "Corner Store")


@pytest.mark.usefixtures("dummy_user")
def test_create_repeated_with_the_same_idempotency_key_replays_it(
    client: TestClient,
) -> None:
    """DESIGN.md Conventions: a repeat with the same Idempotency-Key and request returns
    the original response.
    """
    first = post_payee(client, "Corner Store", IDEMPOTENCY_KEY)
    repeat = post_payee(client, "Corner Store", IDEMPOTENCY_KEY)
    assert response_parts(repeat) == response_parts(first)


def test_create_repeated_with_the_same_idempotency_key_creates_one_payee(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Conventions: a repeat with the same Idempotency-Key and request creates
    no second record.
    """
    post_payee(client, "Corner Store", IDEMPOTENCY_KEY)
    post_payee(client, "Corner Store", IDEMPOTENCY_KEY)
    assert payees_count(connection, dummy_user) == 1


def test_create_returns_name_conflict_problem_for_a_name_in_use_ignoring_case(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Archiving and Deleting: payee names are unique per user, ignoring
    case.
    """
    payee_id = add_payee(connection, dummy_user, "Corner Store")
    response = post_payee(client, "CORNER STORE")
    problem_body = assert_problem(response, 409)
    assert problem_body == expected_name_conflict_problem(
        "payee", expected_reference(payee_id, "Corner Store")
    )


def test_create_returns_name_conflict_problem_for_an_archived_payees_name(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Archiving and Deleting: name uniqueness includes archived records, so
    you unarchive rather than create a duplicate.
    """
    payee_id = add_payee(connection, dummy_user, "Corner Store", archived=True)
    response = post_payee(client, "Corner Store")
    problem_body = with_parsed_existing_archive_time(assert_problem(response, 409))
    assert problem_body == expected_name_conflict_problem(
        "payee", expected_reference(payee_id, "Corner Store", ARCHIVED_AT)
    )


def test_create_accepts_a_name_another_user_has(
    client: TestClient, connection: Connection, alice: World, dummy_user: UUID
) -> None:
    """DESIGN.md Archiving and Deleting: names are unique per user."""
    add_payee(connection, alice.user, "Corner Store")
    response = post_payee(client, "Corner Store")
    payee_id = payee_id_named(connection, "Corner Store", dummy_user)
    assert response.status_code == 201
    assert response.json() == expected_payee(payee_id, "Corner Store")


def test_create_documents_its_name_conflict_problem(client: TestClient) -> None:
    """DESIGN.md OpenAPI: a problem type with extension members has a schema for each
    resource that returns it.
    """
    document = client.get("/openapi.json").json()
    operation = document["paths"][PATH]["post"]
    schemas = document["components"]["schemas"]
    conflict = operation["responses"]["409"]["content"]["application/problem+json"]
    assert conflict["schema"] == {
        "$ref": "#/components/schemas/PayeeNameConflictProblem"
    }
    properties = schemas["PayeeNameConflictProblem"]["properties"]
    assert properties["type"]["const"] == "/problems/name-conflict"
    assert properties["existing"]["$ref"] == "#/components/schemas/PayeeReference"


# ===========
# |   Get   |
# ===========


def test_get_returns_the_payee(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: GET /{resource}/{id} returns one record, archived or
    not.
    """
    payee_id = add_payee(connection, dummy_user, "Corner Store")
    response = client.get(f"{PATH}/{payee_id}")
    assert response.status_code == 200
    assert response.json() == expected_payee(payee_id, "Corner Store")


def test_get_returns_an_archived_payee_with_its_archive_time(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: GET /{resource}/{id} returns one record, archived or
    not, with its archivedAt.
    """
    payee_id = add_payee(connection, dummy_user, "Corner Store", archived=True)
    response = client.get(f"{PATH}/{payee_id}")
    assert response.status_code == 200
    assert with_parsed_archive_time(response.json()) == expected_payee(
        payee_id, "Corner Store", ARCHIVED_AT
    )


@pytest.mark.usefixtures("dummy_user")
def test_get_returns_not_found_problem_for_another_users_payee(
    client: TestClient, alice: World
) -> None:
    """DESIGN.md Status Codes: 404 for not found, including another user's records."""
    response = client.get(f"{PATH}/{alice.payee}")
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


def test_update_returns_the_renamed_payee(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: PUT /{resource}/{id} updates the entire record."""
    payee_id = add_payee(connection, dummy_user, "Corner Store")
    response = put_payee(client, payee_id, {"name": "Corner Shop"})
    assert response.status_code == 200
    assert response.json() == expected_payee(payee_id, "Corner Shop")


@pytest.mark.parametrize("name", ["Corner Store", "CORNER STORE"])
def test_update_accepts_the_payees_own_name_in_any_case(
    client: TestClient, connection: Connection, name: str, dummy_user: UUID
) -> None:
    """DESIGN.md Archiving and Deleting: names are unique per user, ignoring case, so a
    record may keep its own name in any case.
    """
    payee_id = add_payee(connection, dummy_user, "Corner Store")
    response = put_payee(client, payee_id, {"name": name})
    assert response.status_code == 200
    assert response.json() == expected_payee(payee_id, name)


def test_update_returns_validation_problem_for_archived_at_in_the_body(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Conventions: a body with a field the endpoint doesn't declare is
    refused.
    """
    payee_id = add_payee(connection, dummy_user, "Corner Store")
    body = {"name": "Corner Shop", "archivedAt": "2026-11-01T00:00:00Z"}
    response = put_payee(client, payee_id, body)
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/archivedAt"
    )


def test_update_returns_name_conflict_problem_for_another_payees_name(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Archiving and Deleting: payee names are unique per user, ignoring
    case.
    """
    supermarket_id = add_payee(connection, dummy_user, "Supermarket")
    payee_id = add_payee(connection, dummy_user, "Corner Store")
    response = put_payee(client, payee_id, {"name": "supermarket"})
    problem_body = assert_problem(response, 409)
    assert problem_body == expected_name_conflict_problem(
        "payee", expected_reference(supermarket_id, "Supermarket")
    )


def test_update_returns_archived_problem_even_if_the_name_is_in_use(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Errors: editing an archived record comes before name conflicts in the
    error order.
    """
    add_payee(connection, dummy_user, "Supermarket")
    payee_id = add_payee(connection, dummy_user, "Corner Store", archived=True)
    response = put_payee(client, payee_id, {"name": "Supermarket"})
    problem_body = assert_problem(response, 409)
    assert problem_body == ARCHIVED_PROBLEM


def test_update_returns_validation_problem_even_if_the_payee_is_archived(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Errors: request validation comes before editing an archived record in
    the error order.
    """
    payee_id = add_payee(connection, dummy_user, "Corner Store", archived=True)
    response = put_payee(client, payee_id, {"name": " "})
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/name"
    )


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_not_found_problem_for_another_users_payee(
    client: TestClient, alice: World
) -> None:
    """DESIGN.md Status Codes: 404 for not found, including another user's records."""
    response = put_payee(client, alice.payee, {"name": "Corner Shop"})
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


@pytest.mark.usefixtures("dummy_user")
def test_update_returns_not_found_problem_for_a_malformed_id(
    client: TestClient,
) -> None:
    """DESIGN.md Status Codes: 404 for a malformed id in the path."""
    response = put_payee(client, "not-an-id", {"name": "Corner Shop"})
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


def test_update_documents_its_conflict_problems(client: TestClient) -> None:
    """DESIGN.md OpenAPI: a response that can return several problem types lists their
    schemas in a oneOf with a discriminator on type.
    """
    operation = client.get("/openapi.json").json()["paths"][f"{PATH}/{{payeeId}}"]
    conflict = operation["put"]["responses"]["409"]
    assert conflict["content"] == expected_problem_content(
        ("/problems/archived", "ArchivedProblem"),
        ("/problems/name-conflict", "PayeeNameConflictProblem"),
    )


# ==============
# |   Delete   |
# ==============


def test_delete_removes_the_payee(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: DELETE /{resource}/{id} deletes the record."""
    payee_id = add_payee(connection, dummy_user, "Corner Store")
    client.delete(f"{PATH}/{payee_id}")
    assert payees_count(connection, dummy_user) == 0


def test_delete_returns_no_content(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Status Codes: 204 for a successful delete."""
    payee_id = add_payee(connection, dummy_user, "Corner Store")
    response = client.delete(f"{PATH}/{payee_id}")
    assert response.status_code == 204
    assert response.content == b""


def test_delete_returns_in_use_transaction_problem_for_a_payee_a_transaction_uses(
    client: TestClient, connection: Connection, groceries: UUID, dummy_user: UUID
) -> None:
    """DESIGN.md Archiving and Deleting: a record that is still referenced, such as by a
    transaction, cannot be deleted.
    """
    payee_id = add_payee(connection, dummy_user, "Corner Store")
    add_transaction(connection, dummy_user, groceries, payee_id)
    response = client.delete(f"{PATH}/{payee_id}")
    problem_body = assert_problem(response, 409)
    assert problem_body == IN_USE_TRANSACTION_PROBLEM


@pytest.mark.usefixtures("dummy_user")
def test_delete_returns_not_found_problem_for_another_users_payee(
    client: TestClient, alice: World
) -> None:
    """DESIGN.md Status Codes: 404 for not found, including another user's records."""
    response = client.delete(f"{PATH}/{alice.payee}")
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


def test_delete_documents_its_in_use_problem(client: TestClient) -> None:
    """DESIGN.md OpenAPI: each operation's response for a status references the schema
    of the problem type it can return.
    """
    operation = client.get("/openapi.json").json()["paths"][f"{PATH}/{{payeeId}}"]
    conflict = operation["delete"]["responses"]["409"]
    assert conflict["content"] == expected_problem_content(
        ("/problems/in-use/transaction", "InUseTransactionProblem"),
    )


# =============================
# |   Archive and unarchive   |
# =============================


def test_archive_returns_the_archived_payee(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: POST /{resource}/{id}/archive returns the record."""
    payee_id = add_payee(connection, dummy_user, "Corner Store")
    response = client.post(f"{PATH}/{payee_id}/archive")
    assert response.status_code == 200
    assert with_parsed_archive_time(response.json()) == expected_payee(
        payee_id, "Corner Store", transaction_time(connection)
    )


def test_archive_returns_an_archived_payee_unchanged(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: archiving an archived record changes nothing."""
    payee_id = add_payee(connection, dummy_user, "Corner Store", archived=True)
    response = client.post(f"{PATH}/{payee_id}/archive")
    assert response.status_code == 200
    assert with_parsed_archive_time(response.json()) == expected_payee(
        payee_id, "Corner Store", ARCHIVED_AT
    )


def test_unarchive_returns_the_active_payee(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: POST /{resource}/{id}/unarchive returns the
    record.
    """
    payee_id = add_payee(connection, dummy_user, "Corner Store", archived=True)
    response = client.post(f"{PATH}/{payee_id}/unarchive")
    assert response.status_code == 200
    assert response.json() == expected_payee(payee_id, "Corner Store")


def test_unarchive_returns_an_active_payee_unchanged(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: unarchiving an active record changes nothing."""
    payee_id = add_payee(connection, dummy_user, "Corner Store")
    response = client.post(f"{PATH}/{payee_id}/unarchive")
    assert response.status_code == 200
    assert response.json() == expected_payee(payee_id, "Corner Store")


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize("action", ["archive", "unarchive"])
def test_archive_actions_return_not_found_problem_for_another_users_payee(
    client: TestClient, alice: World, action: str
) -> None:
    """DESIGN.md Status Codes: 404 for not found, including another user's records."""
    response = client.post(f"{PATH}/{alice.payee}/{action}")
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
