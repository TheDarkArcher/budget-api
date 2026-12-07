"""Tests for the ``/api/v1/items`` endpoints."""

from datetime import datetime
from decimal import Decimal
from functools import partial
from typing import Any
from uuid import UUID, uuid4

import httpx2
import pytest
from constants import ARCHIVED_AT, EARLIER, IDEMPOTENCY_KEY
from fastapi.testclient import TestClient
from problems import (
    NOT_FOUND_PROBLEM,
    assert_problem,
    body_validation_problem,
    expected_name_conflict_problem,
    invalid_reference_problem,
    with_parsed_existing_archive_time,
    without_error_details,
)
from records import (
    ITEMS,
    World,
    add_item,
    add_item_category,
    add_size,
    add_tag,
    archive_item,
    archive_size,
    table_id_named,
    table_rows_count,
    tag_item,
)
from responses import expected_reference, response_parts, with_parsed_archive_time
from sql import one
from sqlalchemy import Connection, tstring

from app.domain.items import SizeUnit

# ============================
# |   Helpers and fixtures   |
# ============================


PATH = "/api/v1/items"
UNKNOWN_CATEGORY_ERROR = {
    "detail": "There is no active item category with this id.",
    "pointer": "/itemCategoryId",
}
UNKNOWN_TAG_DETAIL = "There is no tag with this id."
SIZES = [{"value": "2", "unit": "L"}]

item_id_named = partial(table_id_named, ITEMS)
items_count = partial(table_rows_count, ITEMS)


def post_item(
    client: TestClient, body: dict[str, Any], key: str | None = None
) -> httpx2.Response:
    headers = {} if key is None else {"Idempotency-Key": key}
    return client.post(PATH, json=body, headers=headers)


def size_id_of(connection: Connection, item: UUID, value: str, unit: str) -> UUID:
    size: UUID = one(
        connection,
        tstring(t"""
            SELECT id
            FROM item_sizes
            WHERE item_id = {item}
                AND size_value = {Decimal(value)}
                AND size_unit = {SizeUnit(unit)}
        """),
    )
    return size


def expected_item(
    item_id: UUID,
    name: str,
    item_category: dict[str, Any],
    sizes: list[dict[str, Any]],
    archived_at: datetime | None = None,
    *,
    tags: tuple[dict[str, Any], ...] = (),
) -> dict[str, Any]:
    return {
        "id": str(item_id),
        "name": name,
        "archivedAt": archived_at,
        "itemCategory": item_category,
        "sizes": sizes,
        "tags": list(tags),
    }


def expected_size(
    size_id: UUID, value: str, unit: str, archived_at: datetime | None = None
) -> dict[str, Any]:
    return {"id": str(size_id), "value": value, "unit": unit, "archivedAt": archived_at}


def expected_tag(tag_id: UUID, name: str) -> dict[str, Any]:
    return {"id": str(tag_id), "name": name}


def unknown_tag_error(index: int) -> dict[str, str]:
    return {"detail": UNKNOWN_TAG_DETAIL, "pointer": f"/tagIds/{index}"}


def expected_item_name_conflict_problem(
    existing: dict[str, Any], item_category: dict[str, Any]
) -> dict[str, Any]:
    return {
        **expected_name_conflict_problem("item", existing),
        "itemCategory": item_category,
    }


def with_parsed_archive_times(body: dict[str, Any]) -> dict[str, Any]:
    """Return an archived item's body with its own and its sizes' times parsed."""
    sizes = [with_parsed_archive_time(size) for size in body["sizes"]]
    return {**with_parsed_archive_time(body), "sizes": sizes}


def invalid_item_category_id(
    connection: Connection, user: UUID, alice: World, reference: str
) -> UUID:
    match reference:
        case "another user's":
            return alice.item_category
        case "archived":
            return add_item_category(connection, user, "Old", archived=True)
        case _:
            return uuid4()


def invalid_tag_id(alice: World, reference: str) -> UUID:
    match reference:
        case "another user's":
            return alice.tag
        case _:
            return uuid4()


# ==============
# |   Create   |
# ==============


def test_create_returns_the_new_item_with_its_category_and_sizes(
    client: TestClient, connection: Connection, drinks: UUID, dummy_user: UUID
) -> None:
    response = post_item(
        client, {"name": "Milk", "itemCategoryId": str(drinks), "sizes": SIZES}
    )
    item_id = item_id_named(connection, "Milk", dummy_user)
    assert response.status_code == 201
    assert response.headers["location"] == f"{PATH}/{item_id}"
    assert response.json() == expected_item(
        item_id,
        "Milk",
        expected_reference(drinks, "Drinks"),
        [expected_size(size_id_of(connection, item_id, "2", "L"), "2", "L")],
    )


def test_create_returns_the_new_item_with_its_tags(
    client: TestClient, connection: Connection, drinks: UUID, dummy_user: UUID
) -> None:
    dairy = add_tag(connection, dummy_user, "Dairy")
    response = post_item(
        client,
        {
            "name": "Milk",
            "itemCategoryId": str(drinks),
            "sizes": SIZES,
            "tagIds": [str(dairy)],
        },
    )
    item_id = item_id_named(connection, "Milk", dummy_user)
    assert response.status_code == 201
    assert response.json() == expected_item(
        item_id,
        "Milk",
        expected_reference(drinks, "Drinks"),
        [expected_size(size_id_of(connection, item_id, "2", "L"), "2", "L")],
        tags=(expected_tag(dairy, "Dairy"),),
    )


def test_create_repeated_with_the_same_idempotency_key_replays_it(
    client: TestClient, connection: Connection, drinks: UUID, dummy_user: UUID
) -> None:
    body = {"name": "Milk", "itemCategoryId": str(drinks), "sizes": SIZES}
    first = post_item(client, body, IDEMPOTENCY_KEY)
    repeat = post_item(client, body, IDEMPOTENCY_KEY)
    assert response_parts(repeat) == response_parts(first)
    assert items_count(connection, dummy_user) == 1


@pytest.mark.parametrize(
    "body",
    [pytest.param({"sizes": []}, id="empty"), pytest.param({}, id="missing")],
)
def test_create_returns_validation_problem_without_a_size(
    client: TestClient,
    connection: Connection,
    drinks: UUID,
    body: dict[str, Any],
    dummy_user: UUID,
) -> None:
    response = post_item(
        client, {"name": "Milk", "itemCategoryId": str(drinks), **body}
    )
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == body_validation_problem("/sizes")
    assert items_count(connection, dummy_user) == 0


def test_create_returns_validation_problem_pointing_at_a_repeated_size(
    client: TestClient, connection: Connection, drinks: UUID, dummy_user: UUID
) -> None:
    # The same size whatever trailing zeros its value has.
    sizes = [
        {"value": "2", "unit": "L"},
        {"value": "500", "unit": "mL"},
        {"value": "2.00", "unit": "L"},
    ]
    response = post_item(
        client, {"name": "Milk", "itemCategoryId": str(drinks), "sizes": sizes}
    )
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == body_validation_problem("/sizes/2")
    assert items_count(connection, dummy_user) == 0


def test_create_returns_validation_problem_pointing_at_a_repeated_tag_id(
    client: TestClient, connection: Connection, drinks: UUID, dummy_user: UUID
) -> None:
    dairy = add_tag(connection, dummy_user, "Dairy")
    basics = add_tag(connection, dummy_user, "Basics")
    response = post_item(
        client,
        {
            "name": "Milk",
            "itemCategoryId": str(drinks),
            "sizes": SIZES,
            "tagIds": [str(dairy), str(basics), str(dairy)],
        },
    )
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == body_validation_problem("/tagIds/2")
    assert items_count(connection, dummy_user) == 0


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("0", id="zero"),
        pytest.param("0.00", id="zero-with-decimals"),
        pytest.param("1.255", id="three-decimal-places"),
        pytest.param("12345678901.5", id="thirteen-digits"),
    ],
)
def test_create_returns_validation_problem_for_a_size_value_out_of_range(
    client: TestClient,
    connection: Connection,
    drinks: UUID,
    value: str,
    dummy_user: UUID,
) -> None:
    sizes = [{"value": "2", "unit": "L"}, {"value": value, "unit": "L"}]
    response = post_item(
        client, {"name": "Milk", "itemCategoryId": str(drinks), "sizes": sizes}
    )
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == body_validation_problem(
        "/sizes/1/value"
    )
    assert items_count(connection, dummy_user) == 0


@pytest.mark.parametrize("unit", ["lb", "ml", "Each"])
def test_create_returns_validation_problem_for_a_unit_outside_the_fixed_list(
    client: TestClient,
    connection: Connection,
    drinks: UUID,
    unit: str,
    dummy_user: UUID,
) -> None:
    sizes = [{"value": "2", "unit": "L"}, {"value": "1", "unit": unit}]
    response = post_item(
        client, {"name": "Milk", "itemCategoryId": str(drinks), "sizes": sizes}
    )
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == body_validation_problem(
        "/sizes/1/unit"
    )
    assert items_count(connection, dummy_user) == 0


@pytest.mark.parametrize(
    "field",
    [
        pytest.param({"id": str(uuid4())}, id="id"),
        pytest.param({"archivedAt": None}, id="archivedAt"),
    ],
)
def test_create_returns_validation_problem_for_a_size_field_it_does_not_take(
    client: TestClient,
    connection: Connection,
    drinks: UUID,
    field: dict[str, Any],
    dummy_user: UUID,
) -> None:
    sizes = [{"value": "2", "unit": "L", **field}]
    response = post_item(
        client, {"name": "Milk", "itemCategoryId": str(drinks), "sizes": sizes}
    )
    problem_body = assert_problem(response, 422)
    (name,) = field
    assert without_error_details(problem_body) == body_validation_problem(
        f"/sizes/0/{name}"
    )
    assert items_count(connection, dummy_user) == 0


@pytest.mark.parametrize("reference", ["unknown", "another user's", "archived"])
def test_create_returns_invalid_reference_problem_for_its_item_category(
    client: TestClient,
    connection: Connection,
    alice: World,
    reference: str,
    dummy_user: UUID,
) -> None:
    category_id = invalid_item_category_id(connection, dummy_user, alice, reference)
    response = post_item(
        client, {"name": "Milk", "itemCategoryId": str(category_id), "sizes": SIZES}
    )
    problem_body = assert_problem(response, 422)
    assert problem_body == invalid_reference_problem(UNKNOWN_CATEGORY_ERROR)
    assert items_count(connection, dummy_user) == 0


@pytest.mark.parametrize("reference", ["unknown", "another user's"])
def test_create_returns_invalid_reference_problem_for_a_tag(
    client: TestClient,
    connection: Connection,
    alice: World,
    drinks: UUID,
    reference: str,
    dummy_user: UUID,
) -> None:
    dairy = add_tag(connection, dummy_user, "Dairy")
    tag_id = invalid_tag_id(alice, reference)
    response = post_item(
        client,
        {
            "name": "Milk",
            "itemCategoryId": str(drinks),
            "sizes": SIZES,
            "tagIds": [str(dairy), str(tag_id)],
        },
    )
    problem_body = assert_problem(response, 422)
    assert problem_body == invalid_reference_problem(unknown_tag_error(1))
    assert items_count(connection, dummy_user) == 0


@pytest.mark.parametrize(
    ("references", "error"),
    [
        pytest.param(
            {"itemCategoryId": str(uuid4())},
            UNKNOWN_CATEGORY_ERROR,
            id="itemCategoryId",
        ),
        pytest.param({"tagIds": [str(uuid4())]}, unknown_tag_error(0), id="tagIds"),
    ],
)
def test_create_returns_invalid_reference_problem_even_if_the_name_is_in_use(
    client: TestClient,
    connection: Connection,
    drinks: UUID,
    references: dict[str, Any],
    error: dict[str, str],
    dummy_user: UUID,
) -> None:
    add_item(connection, dummy_user, drinks, "Milk")
    response = post_item(
        client,
        {"name": "Milk", "itemCategoryId": str(drinks), "sizes": SIZES, **references},
    )
    problem_body = assert_problem(response, 422)
    assert problem_body == invalid_reference_problem(error)


def test_create_returns_name_conflict_problem_for_a_name_in_use_ignoring_case(
    client: TestClient, connection: Connection, drinks: UUID, dummy_user: UUID
) -> None:
    dairy = add_item_category(connection, dummy_user, "Dairy")
    item_id = add_item(connection, dummy_user, dairy, "Milk")
    response = post_item(
        client, {"name": "MILK", "itemCategoryId": str(drinks), "sizes": SIZES}
    )
    problem_body = assert_problem(response, 409)
    assert problem_body == expected_item_name_conflict_problem(
        expected_reference(item_id, "Milk"), expected_reference(dairy, "Dairy")
    )
    assert items_count(connection, dummy_user) == 1


def test_create_returns_name_conflict_problem_for_an_archived_items_name(
    client: TestClient, connection: Connection, drinks: UUID, dummy_user: UUID
) -> None:
    item_id = add_item(connection, dummy_user, drinks, "Milk", archived=True)
    response = post_item(
        client, {"name": "Milk", "itemCategoryId": str(drinks), "sizes": SIZES}
    )
    problem_body = with_parsed_existing_archive_time(assert_problem(response, 409))
    assert problem_body == expected_item_name_conflict_problem(
        expected_reference(item_id, "Milk", ARCHIVED_AT),
        expected_reference(drinks, "Drinks"),
    )


def test_create_accepts_a_name_another_user_has(
    client: TestClient,
    connection: Connection,
    alice: World,
    drinks: UUID,
    dummy_user: UUID,
) -> None:
    add_item(connection, alice.user, alice.item_category, "Juice")
    response = post_item(
        client, {"name": "Juice", "itemCategoryId": str(drinks), "sizes": SIZES}
    )
    item_id = item_id_named(connection, "Juice", dummy_user)
    assert response.status_code == 201
    assert response.json() == expected_item(
        item_id,
        "Juice",
        expected_reference(drinks, "Drinks"),
        [expected_size(size_id_of(connection, item_id, "2", "L"), "2", "L")],
    )


def test_create_documents_its_name_conflict_problem(client: TestClient) -> None:
    document = client.get("/openapi.json").json()
    operation = document["paths"][PATH]["post"]
    schemas = document["components"]["schemas"]
    conflict = operation["responses"]["409"]["content"]["application/problem+json"]
    assert conflict["schema"] == {
        "$ref": "#/components/schemas/ItemNameConflictProblem"
    }
    properties = schemas["ItemNameConflictProblem"]["properties"]
    assert properties["type"]["const"] == "/problems/name-conflict"
    assert properties["existing"]["$ref"] == "#/components/schemas/ItemReference"
    assert (
        properties["itemCategory"]["$ref"]
        == "#/components/schemas/ItemCategoryReference"
    )


# ===========
# |   Get   |
# ===========


def test_get_returns_the_item_with_its_category_and_sizes(
    client: TestClient, connection: Connection, drinks: UUID, dummy_user: UUID
) -> None:
    item_id = add_item(connection, dummy_user, drinks, "Milk")
    size_id = add_size(connection, item_id, "2", "L")
    response = client.get(f"{PATH}/{item_id}")
    assert response.status_code == 200
    assert response.json() == expected_item(
        item_id,
        "Milk",
        expected_reference(drinks, "Drinks"),
        [expected_size(size_id, "2", "L")],
    )


def test_get_returns_the_items_tags_ordered_by_name_ignoring_case(
    client: TestClient, connection: Connection, drinks: UUID, dummy_user: UUID
) -> None:
    item_id = add_item(connection, dummy_user, drinks, "Milk")
    size_id = add_size(connection, item_id, "2", "L")
    dairy = add_tag(connection, dummy_user, "dairy")
    basics = add_tag(connection, dummy_user, "Basics")
    tag_item(connection, item_id, dairy)
    tag_item(connection, item_id, basics)
    response = client.get(f"{PATH}/{item_id}")
    assert response.status_code == 200
    assert response.json() == expected_item(
        item_id,
        "Milk",
        expected_reference(drinks, "Drinks"),
        [expected_size(size_id, "2", "L")],
        tags=(expected_tag(basics, "Basics"), expected_tag(dairy, "dairy")),
    )


def test_get_leaves_out_archived_sizes(
    client: TestClient, connection: Connection, drinks: UUID, dummy_user: UUID
) -> None:
    item_id = add_item(connection, dummy_user, drinks, "Milk")
    size_id = add_size(connection, item_id, "2", "L")
    add_size(connection, item_id, "1", "L", archived=True)
    response = client.get(f"{PATH}/{item_id}")
    assert response.status_code == 200
    assert response.json() == expected_item(
        item_id,
        "Milk",
        expected_reference(drinks, "Drinks"),
        [expected_size(size_id, "2", "L")],
    )


def test_get_returns_an_archived_item_with_the_sizes_archived_with_it(
    client: TestClient, connection: Connection, drinks: UUID, dummy_user: UUID
) -> None:
    item_id = add_item(connection, dummy_user, drinks, "Milk")
    size_id = add_size(connection, item_id, "2", "L", archived=True)
    earlier_size_id = add_size(connection, item_id, "1", "L")
    archive_size(connection, earlier_size_id, EARLIER)
    archive_item(connection, item_id)
    response = client.get(f"{PATH}/{item_id}")
    assert response.status_code == 200
    assert with_parsed_archive_times(response.json()) == expected_item(
        item_id,
        "Milk",
        expected_reference(drinks, "Drinks"),
        [expected_size(size_id, "2", "L", ARCHIVED_AT)],
        ARCHIVED_AT,
    )


@pytest.mark.usefixtures("dummy_user")
def test_get_returns_not_found_problem_for_another_users_item(
    client: TestClient, alice: World
) -> None:
    response = client.get(f"{PATH}/{alice.item}")
    assert assert_problem(response, 404) == NOT_FOUND_PROBLEM


@pytest.mark.usefixtures("dummy_user")
def test_get_returns_not_found_problem_for_a_malformed_id(client: TestClient) -> None:
    response = client.get(f"{PATH}/not-a-uuid")
    assert assert_problem(response, 404) == NOT_FOUND_PROBLEM
