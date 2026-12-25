"""Tests for the ``/api/v1/items`` endpoints."""

from datetime import datetime
from functools import partial
from typing import Any
from uuid import UUID, uuid4

import httpx2
import pytest
from api_calls import (
    expected_page,
    expected_reference,
    expected_tag,
    post_record,
    put_record,
    response_parts,
    with_parsed_archive_time,
    with_parsed_page_archive_times,
)
from constants import ARCHIVED_AT, EARLIER, IDEMPOTENCY_KEY
from fastapi.testclient import TestClient
from problems import (
    ARCHIVED_PROBLEM,
    ARCHIVED_TYPE,
    IN_USE_TRANSACTION_PROBLEM,
    IN_USE_TRANSACTION_TYPE,
    NAME_CONFLICT_TYPE,
    NOT_FOUND_PROBLEM,
    PARENT_ARCHIVED_ITEM_CATEGORY_TYPE,
    assert_documents_problem_schema,
    assert_problem,
    documented_problem_content,
    expected_body_validation_problem,
    expected_invalid_reference_problem,
    expected_name_conflict_problem,
    expected_parameter_validation_problem,
    expected_problem_content,
    with_parsed_existing_archive_time,
    with_parsed_item_category_archive_time,
    without_error_details,
)
from records import (
    ITEMS,
    World,
    add_item,
    add_item_category,
    add_size,
    add_tag,
    add_transaction_category,
    archive_category_link,
    archive_item,
    archive_item_category,
    archive_size,
    archive_transaction_category,
    link_categories,
    size_id_of,
    table_id_named,
    table_rows_count,
    tag_item,
    use_size,
)
from sql import transaction_time
from sqlalchemy import Connection

# ============================
# |   Helpers and fixtures   |
# ============================


PATH = "/api/v1/items"
UNKNOWN_CATEGORY_ERROR = {
    "detail": "There is no active item category with this id.",
    "pointer": "/itemCategoryId",
}
UNKNOWN_TAG_DETAIL = "There is no tag with this id."
# A size that takes up two litres, and the sizes of most new items.
TWO_LITRES_BODY = {"value": "2", "unit": "L"}
SIZES = [TWO_LITRES_BODY]
REPEATED_SIZES = [
    pytest.param(TWO_LITRES_BODY, id="same value"),
    pytest.param({"value": "2.00", "unit": "L"}, id="trailing zeros"),
]

item_id_named = partial(table_id_named, ITEMS)
items_count = partial(table_rows_count, ITEMS)


post_item = partial(post_record, PATH)


def item_body(name: str, item_category: UUID | str, **fields: Any) -> dict[str, Any]:
    """An item's request body with the name, item category and other fields given."""
    return {"name": name, "itemCategoryId": str(item_category), **fields}


def post_item_with_size_value(
    client: TestClient, item_category: UUID, value: str
) -> httpx2.Response:
    """Create a Milk item whose second size has the value given."""
    sizes = [TWO_LITRES_BODY, {"value": value, "unit": "L"}]
    return post_item(client, item_body("Milk", item_category, sizes=sizes))


def refused_size_value_problem(
    client: TestClient, item_category: UUID, value: str
) -> dict[str, Any]:
    """Create an item with a size of the value given and return the problem it got.

    The problem is checked to be a 422 and returned without Pydantic's details.
    """
    response = post_item_with_size_value(client, item_category, value)
    return without_error_details(assert_problem(response, 422))


put_item = partial(put_record, PATH)


def add_item_with_size(
    connection: Connection, user: UUID, item_category: UUID, name: str
) -> UUID:
    """Insert an active item whose only size is 2 L, and return its id."""
    item = add_item(connection, user, item_category, name)
    add_size(connection, item, "2", "L")
    return item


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


def expected_parent_archived_problem(item_category: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": PARENT_ARCHIVED_ITEM_CATEGORY_TYPE,
        "title": "Item category archived",
        "status": 409,
        "detail": f"The item category '{item_category['name']}' is archived;"
        " unarchive it before the item.",
        "itemCategory": item_category,
    }


def expected_unknown_tag_error(index: int) -> dict[str, str]:
    return {"detail": UNKNOWN_TAG_DETAIL, "pointer": f"/tagIds/{index}"}


def expected_item_name_conflict_problem(
    existing: dict[str, Any], item_category: dict[str, Any]
) -> dict[str, Any]:
    return {
        **expected_name_conflict_problem("item", existing),
        "itemCategory": item_category,
    }


def with_parsed_item_archive_times(body: dict[str, Any]) -> dict[str, Any]:
    """Return an archived item's body with its own and its sizes' times parsed."""
    sizes = [with_parsed_archive_time(size) for size in body["sizes"]]
    return {**with_parsed_archive_time(body), "sizes": sizes}


def expected_item_list_row(
    item_id: UUID,
    name: str,
    item_category: dict[str, Any],
    archived_at: datetime | None = None,
) -> dict[str, Any]:
    return {
        "id": str(item_id),
        "name": name,
        "archivedAt": archived_at,
        "itemCategory": item_category,
    }


def with_parsed_item_list_row_archive_times(row: dict[str, Any]) -> dict[str, Any]:
    """Return an archived list row with its own and its category's times parsed."""
    item_category = with_parsed_archive_time(row["itemCategory"])
    return {**with_parsed_archive_time(row), "itemCategory": item_category}


def filter_params(
    parameters: list[str], item_category: UUID, tag: UUID, transaction_category: UUID
) -> dict[str, str]:
    """Return the query a list filter case sends, for the filters it names."""
    ids = {
        "itemCategoryId": item_category,
        "tagId": tag,
        "transactionCategoryId": transaction_category,
    }
    return {parameter: str(ids[parameter]) for parameter in parameters}


def expected_listed_sizes(
    connection: Connection, item: UUID, states: list[str]
) -> dict[str, Any]:
    """Return the body a list sizes case expects, listing the sizes in its states.

    The active state is the item's 2 L size; the archived state is the 1 L size the
    test adds.
    """
    sizes = {
        "active": expected_size(size_id_of(connection, item, "2", "L"), "2", "L"),
        "archived": expected_size(
            size_id_of(connection, item, "1", "L"), "1", "L", ARCHIVED_AT
        ),
    }
    return {"data": [sizes[state] for state in states]}


def unknown_filter_id(alice: World, parameter: str, reference: str) -> UUID:
    match (parameter, reference):
        case ("itemCategoryId", "another user's"):
            return alice.item_category
        case ("tagId", "another user's"):
            return alice.tag
        case ("transactionCategoryId", "another user's"):
            return alice.transaction_category
        case _:
            return uuid4()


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


@pytest.fixture
def milk_with_size(connection: Connection, milk: UUID) -> UUID:
    add_size(connection, milk, "2", "L")
    return milk


@pytest.fixture
def archived_milk(connection: Connection, milk: UUID) -> UUID:
    add_size(connection, milk, "2", "L", archived=True)
    archive_item(connection, milk)
    return milk


# ============
# |   List   |
# ============


def test_list_returns_rows_with_their_item_category(
    client: TestClient, connection: Connection, drinks: UUID, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: item list rows hold only id, name, archivedAt and
    itemCategory as a nested reference.
    """
    cola = add_item(connection, dummy_user, drinks, "Cola")
    response = client.get(PATH)
    assert response.status_code == 200
    assert response.json() == expected_page(
        [expected_item_list_row(cola, "Cola", expected_reference(drinks, "Drinks"))],
        total_items=1,
        total_pages=1,
    )


def test_list_leaves_out_another_users_items(
    client: TestClient,
    connection: Connection,
    alice: World,
    drinks: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Users (Skeleton): each user only ever sees their own data."""
    add_item(connection, alice.user, alice.item_category, "Cola")
    juice = add_item(connection, dummy_user, drinks, "Juice")
    response = client.get(PATH)
    assert response.status_code == 200
    assert response.json() == expected_page(
        [expected_item_list_row(juice, "Juice", expected_reference(drinks, "Drinks"))],
        total_items=1,
        total_pages=1,
    )


def test_list_accepts_a_sort_by_item_category(
    client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: items take ?sort=itemCategory, ordering
    case-insensitively by item category name, then item name.
    """
    pantry = add_item_category(connection, dummy_user, "Pantry")
    bakery = add_item_category(connection, dummy_user, "bakery")
    zest = add_item(connection, dummy_user, pantry, "Zest")
    apple = add_item(connection, dummy_user, pantry, "apple")
    bread = add_item(connection, dummy_user, bakery, "Bread")
    response = client.get(PATH, params={"sort": "itemCategory"})
    assert response.status_code == 200
    expected_bakery_reference = expected_reference(bakery, "bakery")
    expected_pantry_reference = expected_reference(pantry, "Pantry")
    # Sorted by name alone, apple would come first.
    assert response.json() == expected_page(
        [
            expected_item_list_row(bread, "Bread", expected_bakery_reference),
            expected_item_list_row(apple, "apple", expected_pantry_reference),
            expected_item_list_row(zest, "Zest", expected_pantry_reference),
        ],
        total_items=3,
        total_pages=1,
    )


def test_list_returns_only_items_in_the_item_category_asked_for(
    client: TestClient, connection: Connection, drinks: UUID, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: items take the filter ?itemCategoryId=."""
    dairy = add_item_category(connection, dummy_user, "Dairy")
    cola = add_item(connection, dummy_user, drinks, "Cola")
    add_item(connection, dummy_user, dairy, "Milk")
    response = client.get(PATH, params={"itemCategoryId": str(drinks)})
    assert response.status_code == 200
    assert response.json() == expected_page(
        [expected_item_list_row(cola, "Cola", expected_reference(drinks, "Drinks"))],
        total_items=1,
        total_pages=1,
    )


def test_list_returns_only_items_with_any_one_of_the_tags_asked_for(
    client: TestClient,
    connection: Connection,
    drinks: UUID,
    milk: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Lookup Resources: ?tagId= is repeatable, matching an item that has any
    one of the tags given.
    """
    dairy = add_tag(connection, dummy_user, "Dairy")
    basics = add_tag(connection, dummy_user, "Basics")
    treats = add_tag(connection, dummy_user, "Treats")
    cola = add_item(connection, dummy_user, drinks, "Cola")
    juice = add_item(connection, dummy_user, drinks, "Juice")
    kefir = add_item(connection, dummy_user, drinks, "Kefir")
    add_item(connection, dummy_user, drinks, "Water")
    tag_item(connection, cola, treats)
    tag_item(connection, juice, basics)
    tag_item(connection, kefir, dairy)
    tag_item(connection, milk, dairy)
    tag_item(connection, milk, basics)
    response = client.get(PATH, params=[("tagId", str(dairy)), ("tagId", str(basics))])
    assert response.status_code == 200
    expected_drinks_reference = expected_reference(drinks, "Drinks")
    assert response.json() == expected_page(
        [
            expected_item_list_row(juice, "Juice", expected_drinks_reference),
            expected_item_list_row(kefir, "Kefir", expected_drinks_reference),
            expected_item_list_row(milk, "Milk", expected_drinks_reference),
        ],
        total_items=3,
        total_pages=1,
    )


def test_list_returns_only_items_in_the_transaction_category_asked_for(
    client: TestClient,
    connection: Connection,
    groceries: UUID,
    snacks: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Lookup Resources: items take the filter ?transactionCategoryId=,
    matched through the item category's links.
    """
    bills = add_transaction_category(connection, dummy_user, "Bills")
    household = add_item_category(connection, dummy_user, "Household")
    pantry = add_item_category(connection, dummy_user, "Pantry")
    link_categories(connection, groceries, snacks)
    link_categories(connection, bills, household)
    link_categories(connection, groceries, pantry)
    archive_category_link(connection, groceries, pantry)
    crisps = add_item(connection, dummy_user, snacks, "Crisps")
    add_item(connection, dummy_user, household, "Soap")
    add_item(connection, dummy_user, pantry, "Rice")
    response = client.get(PATH, params={"transactionCategoryId": str(groceries)})
    assert response.status_code == 200
    assert response.json() == expected_page(
        [
            expected_item_list_row(
                crisps, "Crisps", expected_reference(snacks, "Snacks")
            )
        ],
        total_items=1,
        total_pages=1,
    )


def test_list_filters_by_transaction_category_when_either_category_is_archived(
    client: TestClient,
    connection: Connection,
    groceries: UUID,
    snacks: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Lookup Resources: ?transactionCategoryId= matches through links that
    don't apply while either category is archived.
    """
    pantry = add_item_category(connection, dummy_user, "Pantry")
    link_categories(connection, groceries, snacks)
    link_categories(connection, groceries, pantry)
    crisps = add_item(connection, dummy_user, snacks, "Crisps")
    rice = add_item(connection, dummy_user, pantry, "Rice")
    # An archived item category's items are archived too.
    archive_item(connection, rice)
    archive_item_category(connection, pantry)
    archive_transaction_category(connection, groceries)
    response = client.get(
        PATH, params={"transactionCategoryId": str(groceries), "archived": "all"}
    )
    assert response.status_code == 200
    assert with_parsed_page_archive_times(
        response.json(), with_parsed_item_list_row_archive_times
    ) == expected_page(
        [
            expected_item_list_row(
                crisps, "Crisps", expected_reference(snacks, "Snacks")
            ),
            expected_item_list_row(
                rice,
                "Rice",
                expected_reference(pantry, "Pantry", ARCHIVED_AT),
                ARCHIVED_AT,
            ),
        ],
        total_items=2,
        total_pages=1,
    )


@pytest.mark.parametrize(
    ("parameters", "expected_names"),
    [
        pytest.param(
            ["itemCategoryId", "tagId"], ["Bath salts"], id="item category and tag"
        ),
        pytest.param(
            ["tagId", "transactionCategoryId"],
            ["Crisps"],
            id="tag and transaction category",
        ),
        pytest.param(
            ["itemCategoryId", "transactionCategoryId"],
            [],
            id="item category and transaction category",
        ),
    ],
)
def test_list_returns_only_items_that_match_every_filter_given(
    client: TestClient,
    connection: Connection,
    groceries: UUID,
    snacks: UUID,
    dummy_user: UUID,
    parameters: list[str],
    expected_names: list[str],
) -> None:
    """DESIGN.md Lookup Resources: an item must match every filter given."""
    bills = add_transaction_category(connection, dummy_user, "Bills")
    household = add_item_category(connection, dummy_user, "Household")
    salty = add_tag(connection, dummy_user, "Salty")
    link_categories(connection, bills, household)
    link_categories(connection, groceries, snacks)
    bath_salts = add_item(connection, dummy_user, household, "Bath salts")
    add_item(connection, dummy_user, household, "Soap")
    crisps = add_item(connection, dummy_user, snacks, "Crisps")
    add_item(connection, dummy_user, snacks, "Chocolate")
    tag_item(connection, bath_salts, salty)
    tag_item(connection, crisps, salty)
    # In pairs, as an item category's items all match a transaction category or
    # none do, so no one request can show all three filters leaving items out.
    response = client.get(
        PATH, params=filter_params(parameters, household, salty, groceries)
    )
    assert response.status_code == 200
    expected_rows_by_name = {
        "Bath salts": expected_item_list_row(
            bath_salts, "Bath salts", expected_reference(household, "Household")
        ),
        "Crisps": expected_item_list_row(
            crisps, "Crisps", expected_reference(snacks, "Snacks")
        ),
    }
    assert response.json() == expected_page(
        [expected_rows_by_name[name] for name in expected_names],
        total_items=len(expected_names),
        total_pages=1 if expected_names else 0,
    )


@pytest.mark.parametrize(
    "parameter", ["itemCategoryId", "tagId", "transactionCategoryId"]
)
@pytest.mark.parametrize("reference", ["unknown", "another user's"])
def test_list_returns_no_items_for_a_filter_id_the_user_lacks(
    client: TestClient,
    connection: Connection,
    alice: World,
    drinks: UUID,
    dummy_user: UUID,
    parameter: str,
    reference: str,
) -> None:
    """DESIGN.md Conventions: an unknown, another user's or an archived id in a filter
    only narrows the result.
    """
    add_item(connection, dummy_user, drinks, "Cola")
    filter_id = unknown_filter_id(alice, parameter, reference)
    response = client.get(PATH, params={parameter: str(filter_id), "archived": "all"})
    assert response.status_code == 200
    assert response.json() == expected_page([], total_items=0, total_pages=0)


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize(
    "parameter", ["itemCategoryId", "tagId", "transactionCategoryId"]
)
def test_list_returns_validation_problem_for_a_malformed_filter_id(
    client: TestClient, parameter: str
) -> None:
    """DESIGN.md Conventions: an id in a query parameter must be well-formed."""
    response = client.get(PATH, params={parameter: "not-an-id"})
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_parameter_validation_problem(
        parameter
    )


def test_list_documents_its_tag_filter_as_an_array(
    openapi_document: dict[str, Any],
) -> None:
    """DESIGN.md OpenAPI: a parameter's schema carries the constraints it can express,
    such as ?tagId= being repeatable.
    """
    operation = openapi_document["paths"][PATH]["get"]
    (parameter,) = [
        parameter
        for parameter in operation["parameters"]
        if parameter["name"] == "tagId"
    ]
    assert parameter["schema"]["type"] == "array"
    assert parameter["schema"]["items"] == {"type": "string", "format": "uuid"}


# ==============
# |   Create   |
# ==============


def test_create_returns_created_with_the_items_location(
    client: TestClient, connection: Connection, drinks: UUID, dummy_user: UUID
) -> None:
    """DESIGN.md Status Codes: 201 for created, with a Location header holding the new
    record's path.
    """
    response = post_item(client, item_body("Milk", drinks, sizes=SIZES))
    item_id = item_id_named(connection, "Milk", dummy_user)
    assert response.status_code == 201
    assert response.headers["location"] == f"{PATH}/{item_id}"


def test_create_returns_the_new_item_with_its_category_and_sizes(
    client: TestClient, connection: Connection, drinks: UUID, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: POST returns the whole item, as GET /items/{itemId}
    does.
    """
    response = post_item(client, item_body("Milk", drinks, sizes=SIZES))
    item_id = item_id_named(connection, "Milk", dummy_user)
    assert response.status_code == 201
    assert response.json() == expected_item(
        item_id,
        "Milk",
        expected_reference(drinks, "Drinks"),
        [expected_size(size_id_of(connection, item_id, "2", "L"), "2", "L")],
    )


def test_create_returns_the_new_item_with_its_tags(
    client: TestClient, connection: Connection, drinks: UUID, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: items take optional tagIds."""
    dairy = add_tag(connection, dummy_user, "Dairy")
    response = post_item(
        client,
        item_body("Milk", drinks, sizes=SIZES, tagIds=[str(dairy)]),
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
    client: TestClient, drinks: UUID
) -> None:
    """DESIGN.md Conventions: a repeat with the same Idempotency-Key and request returns
    the original response.
    """
    body = item_body("Milk", drinks, sizes=SIZES)
    original = post_item(client, body, IDEMPOTENCY_KEY)
    repeat = post_item(client, body, IDEMPOTENCY_KEY)
    assert response_parts(repeat) == response_parts(original)


def test_create_repeated_with_the_same_idempotency_key_creates_one_item(
    client: TestClient, connection: Connection, drinks: UUID, dummy_user: UUID
) -> None:
    """DESIGN.md Conventions: a repeat with the same Idempotency-Key and request creates
    no second record.
    """
    body = item_body("Milk", drinks, sizes=SIZES)
    post_item(client, body, IDEMPOTENCY_KEY)
    post_item(client, body, IDEMPOTENCY_KEY)
    assert items_count(connection, dummy_user) == 1


@pytest.mark.parametrize(
    "body",
    [pytest.param({"sizes": []}, id="empty"), pytest.param({}, id="missing")],
)
@pytest.mark.usefixtures("dummy_user")
def test_create_returns_validation_problem_without_a_size(
    client: TestClient, drinks: UUID, body: dict[str, Any]
) -> None:
    """DESIGN.md Items: an item has one or more sizes, checked first in HTTP
    handlers.
    """
    response = post_item(client, item_body("Milk", drinks, **body))
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/sizes"
    )


@pytest.mark.parametrize("repeat", REPEATED_SIZES)
@pytest.mark.usefixtures("dummy_user")
def test_create_returns_validation_problem_pointing_at_a_repeated_size(
    client: TestClient, drinks: UUID, repeat: dict[str, str]
) -> None:
    """DESIGN.md Errors: /problems/validation is used for a repeated size in a lookup
    body.
    """
    sizes = [TWO_LITRES_BODY, {"value": "500", "unit": "mL"}, repeat]
    response = post_item(client, item_body("Milk", drinks, sizes=sizes))
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/sizes/2"
    )


def test_create_returns_validation_problem_pointing_at_a_repeated_tag_id(
    client: TestClient, connection: Connection, drinks: UUID, dummy_user: UUID
) -> None:
    """DESIGN.md Errors: /problems/validation is used for a repeated id in a lookup
    body.
    """
    dairy = add_tag(connection, dummy_user, "Dairy")
    basics = add_tag(connection, dummy_user, "Basics")
    response = post_item(
        client,
        item_body(
            "Milk", drinks, sizes=SIZES, tagIds=[str(dairy), str(basics), str(dairy)]
        ),
    )
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/tagIds/2"
    )


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("0", id="zero"),
        pytest.param("0.00", id="zero with decimal places"),
    ],
)
@pytest.mark.usefixtures("dummy_user")
def test_create_returns_validation_problem_for_a_size_value_that_is_not_positive(
    client: TestClient, drinks: UUID, value: str
) -> None:
    """DESIGN.md Items: each size is a positive number, checked first in HTTP
    handlers.
    """
    problem_body = refused_size_value_problem(client, drinks, value)
    assert problem_body == expected_body_validation_problem("/sizes/1/value")


@pytest.mark.usefixtures("dummy_user")
def test_create_returns_validation_problem_for_a_size_value_with_three_decimal_places(
    client: TestClient, drinks: UUID
) -> None:
    """DESIGN.md Items: a size has at most 2 decimal places, checked first in HTTP
    handlers.
    """
    problem_body = refused_size_value_problem(client, drinks, "1.255")
    assert problem_body == expected_body_validation_problem("/sizes/1/value")


@pytest.mark.usefixtures("dummy_user")
def test_create_returns_validation_problem_for_a_size_value_over_twelve_digits(
    client: TestClient, drinks: UUID
) -> None:
    """DESIGN.md Items: a size has at most 12 digits, 2 of them decimal places, checked
    first in HTTP handlers.
    """
    problem_body = refused_size_value_problem(client, drinks, "1234567890123")
    assert problem_body == expected_body_validation_problem("/sizes/1/value")


@pytest.mark.parametrize("unit", ["lb", "ml", "Each"])
@pytest.mark.usefixtures("dummy_user")
def test_create_returns_validation_problem_for_a_unit_outside_the_fixed_list(
    client: TestClient, drinks: UUID, unit: str
) -> None:
    """DESIGN.md Items: units are a fixed list, checked first in HTTP handlers."""
    sizes = [TWO_LITRES_BODY, {"value": "1", "unit": unit}]
    response = post_item(client, item_body("Milk", drinks, sizes=sizes))
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/sizes/1/unit"
    )


@pytest.mark.parametrize(
    "field",
    [
        pytest.param({"id": str(uuid4())}, id="id"),
        pytest.param({"archivedAt": None}, id="archivedAt"),
    ],
)
@pytest.mark.usefixtures("dummy_user")
def test_create_returns_validation_problem_for_a_size_field_it_does_not_take(
    client: TestClient, drinks: UUID, field: dict[str, Any]
) -> None:
    """DESIGN.md Conventions: a body with a field the endpoint doesn't declare, in an
    object nested in it, is refused.
    """
    sizes = [{**TWO_LITRES_BODY, **field}]
    response = post_item(client, item_body("Milk", drinks, sizes=sizes))
    problem_body = assert_problem(response, 422)
    (name,) = field
    assert without_error_details(problem_body) == expected_body_validation_problem(
        f"/sizes/0/{name}"
    )


@pytest.mark.parametrize("reference", ["unknown", "another user's", "archived"])
def test_create_returns_invalid_reference_problem_for_its_item_category(
    client: TestClient,
    connection: Connection,
    alice: World,
    reference: str,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Errors: /problems/invalid-reference is used for an unknown or archived
    id in a request body.
    """
    category_id = invalid_item_category_id(connection, dummy_user, alice, reference)
    response = post_item(client, item_body("Milk", category_id, sizes=SIZES))
    problem_body = assert_problem(response, 422)
    assert problem_body == expected_invalid_reference_problem(UNKNOWN_CATEGORY_ERROR)


@pytest.mark.parametrize("reference", ["unknown", "another user's"])
def test_create_returns_invalid_reference_problem_for_a_tag(
    client: TestClient,
    connection: Connection,
    alice: World,
    drinks: UUID,
    reference: str,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Errors: /problems/invalid-reference is used for an unknown id in a
    request body.
    """
    dairy = add_tag(connection, dummy_user, "Dairy")
    tag_id = invalid_tag_id(alice, reference)
    response = post_item(
        client,
        item_body("Milk", drinks, sizes=SIZES, tagIds=[str(dairy), str(tag_id)]),
    )
    problem_body = assert_problem(response, 422)
    assert problem_body == expected_invalid_reference_problem(
        expected_unknown_tag_error(1)
    )


@pytest.mark.parametrize(
    ("references", "expected_error"),
    [
        pytest.param(
            {"itemCategoryId": str(uuid4())},
            UNKNOWN_CATEGORY_ERROR,
            id="itemCategoryId",
        ),
        pytest.param(
            {"tagIds": [str(uuid4())]}, expected_unknown_tag_error(0), id="tagIds"
        ),
    ],
)
def test_create_returns_invalid_reference_problem_even_if_the_name_is_in_use(
    client: TestClient,
    connection: Connection,
    drinks: UUID,
    references: dict[str, Any],
    expected_error: dict[str, str],
    dummy_user: UUID,
) -> None:
    """DESIGN.md Errors: references come before name conflicts in the error order."""
    add_item(connection, dummy_user, drinks, "Juice")
    response = post_item(
        client,
        item_body("Juice", drinks, sizes=SIZES, **references),
    )
    problem_body = assert_problem(response, 422)
    assert problem_body == expected_invalid_reference_problem(expected_error)


def test_create_returns_name_conflict_problem_for_a_name_in_use_ignoring_case(
    client: TestClient, connection: Connection, drinks: UUID, dummy_user: UUID
) -> None:
    """DESIGN.md Archiving and Deleting: item names are unique per user, ignoring
    case.
    """
    breakfast = add_item_category(connection, dummy_user, "Breakfast")
    item_id = add_item(connection, dummy_user, breakfast, "Juice")
    response = post_item(client, item_body("JUICE", drinks, sizes=SIZES))
    problem_body = assert_problem(response, 409)
    assert problem_body == expected_item_name_conflict_problem(
        expected_reference(item_id, "Juice"), expected_reference(breakfast, "Breakfast")
    )


def test_create_returns_name_conflict_problem_for_an_archived_items_name(
    client: TestClient, connection: Connection, drinks: UUID, dummy_user: UUID
) -> None:
    """DESIGN.md Archiving and Deleting: name uniqueness includes archived records, so
    you unarchive rather than create a duplicate.
    """
    juice = add_item(connection, dummy_user, drinks, "Juice", archived=True)
    response = post_item(client, item_body("Juice", drinks, sizes=SIZES))
    problem_body = with_parsed_existing_archive_time(assert_problem(response, 409))
    assert problem_body == expected_item_name_conflict_problem(
        expected_reference(juice, "Juice", ARCHIVED_AT),
        expected_reference(drinks, "Drinks"),
    )


def test_create_accepts_a_name_another_user_has(
    client: TestClient,
    connection: Connection,
    alice: World,
    drinks: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Archiving and Deleting: names are unique per user."""
    add_item(connection, alice.user, alice.item_category, "Juice")
    response = post_item(client, item_body("Juice", drinks, sizes=SIZES))
    item_id = item_id_named(connection, "Juice", dummy_user)
    assert response.status_code == 201
    assert response.json() == expected_item(
        item_id,
        "Juice",
        expected_reference(drinks, "Drinks"),
        [expected_size(size_id_of(connection, item_id, "2", "L"), "2", "L")],
    )


def test_create_documents_its_name_conflict_problem(
    openapi_document: dict[str, Any],
) -> None:
    """DESIGN.md OpenAPI: a problem type with extension members has a schema for each
    resource that returns it.
    """
    assert_documents_problem_schema(
        openapi_document,
        PATH,
        "post",
        NAME_CONFLICT_TYPE,
        "ItemNameConflictProblem",
        {"existing": "ItemReference", "itemCategory": "ItemCategoryReference"},
    )


# ===========
# |   Get   |
# ===========


def test_get_returns_the_item_with_its_category_and_sizes(
    client: TestClient, connection: Connection, drinks: UUID, milk: UUID
) -> None:
    """DESIGN.md Lookup Resources: GET /items/{itemId} returns the whole item, with its
    item category reference and sizes.
    """
    size_id = add_size(connection, milk, "2", "L")
    response = client.get(f"{PATH}/{milk}")
    assert response.status_code == 200
    assert response.json() == expected_item(
        milk,
        "Milk",
        expected_reference(drinks, "Drinks"),
        [expected_size(size_id, "2", "L")],
    )


def test_get_leaves_out_archived_sizes(
    client: TestClient, connection: Connection, drinks: UUID, milk: UUID
) -> None:
    """DESIGN.md Lookup Resources: items return active sizes only."""
    size_id = add_size(connection, milk, "2", "L")
    add_size(connection, milk, "1", "L", archived=True)
    response = client.get(f"{PATH}/{milk}")
    assert response.status_code == 200
    assert response.json() == expected_item(
        milk,
        "Milk",
        expected_reference(drinks, "Drinks"),
        [expected_size(size_id, "2", "L")],
    )


def test_get_returns_an_archived_item_with_the_sizes_archived_with_it(
    client: TestClient, connection: Connection, drinks: UUID, milk: UUID
) -> None:
    """DESIGN.md Lookup Resources: an archived item returns the sizes archived with
    it.
    """
    size_id = add_size(connection, milk, "2", "L", archived=True)
    earlier_size_id = add_size(connection, milk, "1", "L")
    archive_size(connection, earlier_size_id, EARLIER)
    archive_item(connection, milk)
    response = client.get(f"{PATH}/{milk}")
    assert response.status_code == 200
    assert with_parsed_item_archive_times(response.json()) == expected_item(
        milk,
        "Milk",
        expected_reference(drinks, "Drinks"),
        [expected_size(size_id, "2", "L", ARCHIVED_AT)],
        ARCHIVED_AT,
    )


@pytest.mark.usefixtures("dummy_user")
def test_get_returns_not_found_problem_for_another_users_item(
    client: TestClient, alice: World
) -> None:
    """DESIGN.md Status Codes: 404 for not found, including another user's records."""
    response = client.get(f"{PATH}/{alice.item}")
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


@pytest.mark.usefixtures("dummy_user")
def test_get_returns_not_found_problem_for_a_malformed_id(client: TestClient) -> None:
    """DESIGN.md Status Codes: 404 for a malformed id in the path."""
    response = client.get(f"{PATH}/not-an-id")
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


# ==============
# |   Update   |
# ==============


def test_update_returns_the_item_with_its_new_values(
    client: TestClient, connection: Connection, milk_with_size: UUID, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: a PUT updates the entire record, including the links
    it owns.
    """
    dairy = add_item_category(connection, dummy_user, "Dairy")
    basics = add_tag(connection, dummy_user, "Basics")
    treats = add_tag(connection, dummy_user, "Treats")
    tag_item(connection, milk_with_size, basics)
    response = put_item(
        client,
        milk_with_size,
        item_body(
            "Yoghurt",
            dairy,
            sizes=[{"value": "500", "unit": "g"}],
            tagIds=[str(treats)],
        ),
    )
    assert response.status_code == 200
    assert response.json() == expected_item(
        milk_with_size,
        "Yoghurt",
        expected_reference(dairy, "Dairy"),
        [expected_size(size_id_of(connection, milk_with_size, "500", "g"), "500", "g")],
        tags=(expected_tag(treats, "Treats"),),
    )


def test_update_without_tag_ids_clears_the_tags(
    client: TestClient,
    connection: Connection,
    drinks: UUID,
    milk_with_size: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Conventions: a field left out of a PUT is set as it would be on create,
    so tagIds left out means none.
    """
    tag_item(connection, milk_with_size, add_tag(connection, dummy_user, "Dairy"))
    response = put_item(
        client,
        milk_with_size,
        item_body("Milk", drinks, sizes=SIZES),
    )
    assert response.status_code == 200
    assert response.json() == expected_item(
        milk_with_size,
        "Milk",
        expected_reference(drinks, "Drinks"),
        [expected_size(size_id_of(connection, milk_with_size, "2", "L"), "2", "L")],
    )


@pytest.mark.parametrize("name", ["Juice", "JUICE"])
def test_update_accepts_the_items_own_name_in_any_case(
    client: TestClient,
    connection: Connection,
    drinks: UUID,
    name: str,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Archiving and Deleting: names are unique per user, ignoring case, so a
    record may keep its own name in any case.
    """
    juice = add_item_with_size(connection, dummy_user, drinks, "Juice")
    response = put_item(
        client,
        juice,
        item_body(name, drinks, sizes=SIZES),
    )
    assert response.status_code == 200
    assert response.json() == expected_item(
        juice,
        name,
        expected_reference(drinks, "Drinks"),
        [expected_size(size_id_of(connection, juice, "2", "L"), "2", "L")],
    )


def test_update_returns_validation_problem_for_archived_at_in_the_body(
    client: TestClient, drinks: UUID, milk_with_size: UUID
) -> None:
    """DESIGN.md Conventions: a body with a field the endpoint doesn't declare is
    refused.
    """
    body = item_body("Milk", drinks, sizes=SIZES, archivedAt="2026-11-01T00:00:00Z")
    response = put_item(client, milk_with_size, body)
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/archivedAt"
    )


@pytest.mark.parametrize(
    "body",
    [pytest.param({"sizes": []}, id="empty"), pytest.param({}, id="missing")],
)
def test_update_returns_validation_problem_without_a_size(
    client: TestClient, drinks: UUID, milk_with_size: UUID, body: dict[str, Any]
) -> None:
    """DESIGN.md Items: an item has one or more sizes, checked first in HTTP
    handlers.
    """
    response = put_item(client, milk_with_size, item_body("Milk", drinks, **body))
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/sizes"
    )


@pytest.mark.parametrize("repeat", REPEATED_SIZES)
def test_update_returns_validation_problem_pointing_at_a_repeated_size(
    client: TestClient, drinks: UUID, milk_with_size: UUID, repeat: dict[str, str]
) -> None:
    """DESIGN.md Errors: /problems/validation is used for a repeated size in a lookup
    body.
    """
    sizes = [*SIZES, repeat]
    response = put_item(
        client,
        milk_with_size,
        item_body("Milk", drinks, sizes=sizes),
    )
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/sizes/1"
    )


def test_update_returns_validation_problem_pointing_at_a_repeated_tag_id(
    client: TestClient,
    connection: Connection,
    drinks: UUID,
    milk_with_size: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Errors: /problems/validation is used for a repeated id in a lookup
    body.
    """
    dairy = add_tag(connection, dummy_user, "Dairy")
    response = put_item(
        client,
        milk_with_size,
        item_body("Milk", drinks, sizes=SIZES, tagIds=[str(dairy), str(dairy)]),
    )
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/tagIds/1"
    )


@pytest.mark.parametrize("reference", ["unknown", "another user's", "archived"])
def test_update_returns_invalid_reference_problem_for_its_item_category(
    client: TestClient,
    connection: Connection,
    alice: World,
    milk_with_size: UUID,
    reference: str,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Errors: /problems/invalid-reference is used for an unknown or archived
    id in a request body.
    """
    category_id = invalid_item_category_id(connection, dummy_user, alice, reference)
    response = put_item(
        client,
        milk_with_size,
        item_body("Milk", category_id, sizes=SIZES),
    )
    problem_body = assert_problem(response, 422)
    assert problem_body == expected_invalid_reference_problem(UNKNOWN_CATEGORY_ERROR)


@pytest.mark.parametrize("reference", ["unknown", "another user's"])
def test_update_returns_invalid_reference_problem_for_a_tag(
    client: TestClient,
    connection: Connection,
    alice: World,
    drinks: UUID,
    milk_with_size: UUID,
    reference: str,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Errors: /problems/invalid-reference is used for an unknown id in a
    request body.
    """
    dairy = add_tag(connection, dummy_user, "Dairy")
    tag_id = invalid_tag_id(alice, reference)
    response = put_item(
        client,
        milk_with_size,
        item_body("Milk", drinks, sizes=SIZES, tagIds=[str(dairy), str(tag_id)]),
    )
    problem_body = assert_problem(response, 422)
    assert problem_body == expected_invalid_reference_problem(
        expected_unknown_tag_error(1)
    )


@pytest.mark.parametrize(
    ("references", "expected_error"),
    [
        pytest.param(
            {"itemCategoryId": str(uuid4())},
            UNKNOWN_CATEGORY_ERROR,
            id="itemCategoryId",
        ),
        pytest.param(
            {"tagIds": [str(uuid4())]}, expected_unknown_tag_error(0), id="tagIds"
        ),
    ],
)
def test_update_returns_invalid_reference_problem_even_if_the_name_is_in_use(
    client: TestClient,
    connection: Connection,
    drinks: UUID,
    milk_with_size: UUID,
    references: dict[str, Any],
    expected_error: dict[str, str],
    dummy_user: UUID,
) -> None:
    """DESIGN.md Errors: references come before name conflicts in the error order."""
    add_item_with_size(connection, dummy_user, drinks, "Juice")
    response = put_item(
        client,
        milk_with_size,
        item_body("Juice", drinks, sizes=SIZES, **references),
    )
    problem_body = assert_problem(response, 422)
    assert problem_body == expected_invalid_reference_problem(expected_error)


def test_update_returns_name_conflict_problem_for_another_items_name(
    client: TestClient,
    connection: Connection,
    drinks: UUID,
    milk_with_size: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Archiving and Deleting: item names are unique per user, ignoring
    case.
    """
    breakfast = add_item_category(connection, dummy_user, "Breakfast")
    juice = add_item_with_size(connection, dummy_user, breakfast, "Juice")
    response = put_item(
        client,
        milk_with_size,
        item_body("juice", drinks, sizes=SIZES),
    )
    problem_body = assert_problem(response, 409)
    assert problem_body == expected_item_name_conflict_problem(
        expected_reference(juice, "Juice"), expected_reference(breakfast, "Breakfast")
    )


def test_update_returns_archived_problem_even_if_a_reference_is_invalid(
    client: TestClient, archived_milk: UUID
) -> None:
    """DESIGN.md Errors: editing an archived record comes before references in the error
    order.
    """
    response = put_item(
        client,
        archived_milk,
        item_body("Milk", uuid4(), sizes=SIZES),
    )
    problem_body = assert_problem(response, 409)
    assert problem_body == ARCHIVED_PROBLEM


def test_update_returns_archived_problem_even_if_the_name_is_in_use(
    client: TestClient,
    connection: Connection,
    drinks: UUID,
    archived_milk: UUID,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Errors: editing an archived record comes before name conflicts in the
    error order.
    """
    add_item_with_size(connection, dummy_user, drinks, "Juice")
    response = put_item(
        client,
        archived_milk,
        item_body("Juice", drinks, sizes=SIZES),
    )
    problem_body = assert_problem(response, 409)
    assert problem_body == ARCHIVED_PROBLEM


def test_update_returns_validation_problem_even_if_the_item_is_archived(
    client: TestClient, drinks: UUID, archived_milk: UUID
) -> None:
    """DESIGN.md Errors: request validation comes before editing an archived record in
    the error order.
    """
    response = put_item(
        client,
        archived_milk,
        item_body(" ", drinks, sizes=SIZES),
    )
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/name"
    )


def test_update_returns_not_found_problem_for_another_users_item(
    client: TestClient, alice: World, drinks: UUID
) -> None:
    """DESIGN.md Status Codes: 404 for not found, including another user's records."""
    response = put_item(
        client,
        alice.item,
        item_body("Milk", drinks, sizes=SIZES),
    )
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


def test_update_returns_not_found_problem_for_a_malformed_id(
    client: TestClient, drinks: UUID
) -> None:
    """DESIGN.md Status Codes: 404 for a malformed id in the path."""
    response = put_item(
        client,
        "not-an-id",
        item_body("Milk", drinks, sizes=SIZES),
    )
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


def test_update_documents_its_conflict_problems(
    openapi_document: dict[str, Any],
) -> None:
    """DESIGN.md OpenAPI: a response that can return several problem types lists their
    schemas in a oneOf with a discriminator on type.
    """
    content = documented_problem_content(
        openapi_document, f"{PATH}/{{itemId}}", "put", "409"
    )
    assert content == expected_problem_content(
        (ARCHIVED_TYPE, "ArchivedProblem"),
        (NAME_CONFLICT_TYPE, "ItemNameConflictProblem"),
    )


# ==============
# |   Delete   |
# ==============


def test_delete_returns_no_content(client: TestClient, milk_with_size: UUID) -> None:
    """DESIGN.md Status Codes: 204 for a successful delete."""
    response = client.delete(f"{PATH}/{milk_with_size}")
    assert response.status_code == 204
    assert response.content == b""


def test_delete_removes_the_item(
    client: TestClient, connection: Connection, milk_with_size: UUID, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: DELETE /{resource}/{id} deletes the record."""
    client.delete(f"{PATH}/{milk_with_size}")
    assert items_count(connection, dummy_user) == 0


@pytest.mark.parametrize(
    "archived", [pytest.param(False, id="active"), pytest.param(True, id="archived")]
)
def test_delete_returns_in_use_transaction_problem_for_an_item_a_transaction_uses(
    client: TestClient,
    connection: Connection,
    drinks: UUID,
    archived: bool,
    dummy_user: UUID,
) -> None:
    """DESIGN.md Archiving and Deleting: a record that is still referenced, such as by a
    transaction, cannot be deleted.
    """
    item_id = add_item(connection, dummy_user, drinks, "Milk", archived=archived)
    size_id = add_size(connection, item_id, "2", "L", archived=archived)
    use_size(connection, dummy_user, drinks, size_id)
    response = client.delete(f"{PATH}/{item_id}")
    problem_body = assert_problem(response, 409)
    assert problem_body == IN_USE_TRANSACTION_PROBLEM


@pytest.mark.usefixtures("dummy_user")
def test_delete_returns_not_found_problem_for_another_users_item(
    client: TestClient, alice: World
) -> None:
    """DESIGN.md Status Codes: 404 for not found, including another user's records."""
    response = client.delete(f"{PATH}/{alice.item}")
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


def test_delete_documents_its_in_use_problem(openapi_document: dict[str, Any]) -> None:
    """DESIGN.md OpenAPI: each operation's response for a status references the schema
    of the problem type it can return.
    """
    content = documented_problem_content(
        openapi_document, f"{PATH}/{{itemId}}", "delete", "409"
    )
    assert content == expected_problem_content(
        (IN_USE_TRANSACTION_TYPE, "InUseTransactionProblem"),
    )


# =============================
# |   Archive and unarchive   |
# =============================


def test_archive_returns_the_item_with_the_sizes_archived_with_it(
    client: TestClient, connection: Connection, drinks: UUID, milk_with_size: UUID
) -> None:
    """DESIGN.md Lookup Resources: an archived item returns the sizes archived with
    it.
    """
    size_id = size_id_of(connection, milk_with_size, "2", "L")
    response = client.post(f"{PATH}/{milk_with_size}/archive")
    assert response.status_code == 200
    expected_archived_at = transaction_time(connection)
    assert with_parsed_item_archive_times(response.json()) == expected_item(
        milk_with_size,
        "Milk",
        expected_reference(drinks, "Drinks"),
        [expected_size(size_id, "2", "L", expected_archived_at)],
        expected_archived_at,
    )


def test_archive_returns_an_archived_item_unchanged(
    client: TestClient, connection: Connection, drinks: UUID, archived_milk: UUID
) -> None:
    """DESIGN.md Lookup Resources: archiving an archived record changes nothing."""
    size_id = size_id_of(connection, archived_milk, "2", "L")
    response = client.post(f"{PATH}/{archived_milk}/archive")
    assert response.status_code == 200
    assert with_parsed_item_archive_times(response.json()) == expected_item(
        archived_milk,
        "Milk",
        expected_reference(drinks, "Drinks"),
        [expected_size(size_id, "2", "L", ARCHIVED_AT)],
        ARCHIVED_AT,
    )


def test_unarchive_returns_the_active_item_with_the_sizes_restored_with_it(
    client: TestClient, connection: Connection, drinks: UUID, archived_milk: UUID
) -> None:
    """DESIGN.md Lookup Resources: unarchive returns the whole item, as GET
    /items/{itemId} does.
    """
    size_id = size_id_of(connection, archived_milk, "2", "L")
    response = client.post(f"{PATH}/{archived_milk}/unarchive")
    assert response.status_code == 200
    assert response.json() == expected_item(
        archived_milk,
        "Milk",
        expected_reference(drinks, "Drinks"),
        [expected_size(size_id, "2", "L")],
    )


def test_unarchive_returns_an_active_item_unchanged(
    client: TestClient, connection: Connection, drinks: UUID, milk_with_size: UUID
) -> None:
    """DESIGN.md Lookup Resources: unarchiving an active record changes nothing."""
    response = client.post(f"{PATH}/{milk_with_size}/unarchive")
    assert response.status_code == 200
    assert response.json() == expected_item(
        milk_with_size,
        "Milk",
        expected_reference(drinks, "Drinks"),
        [expected_size(size_id_of(connection, milk_with_size, "2", "L"), "2", "L")],
    )


def test_unarchive_returns_parent_archived_problem_for_an_archived_item_category(
    client: TestClient, connection: Connection, drinks: UUID, archived_milk: UUID
) -> None:
    """DESIGN.md Archiving and Deleting: an item can't be unarchived while its item
    category is archived.
    """
    archive_item_category(connection, drinks)
    response = client.post(f"{PATH}/{archived_milk}/unarchive")
    problem_body = with_parsed_item_category_archive_time(assert_problem(response, 409))
    assert problem_body == expected_parent_archived_problem(
        expected_reference(drinks, "Drinks", ARCHIVED_AT)
    )


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize("action", ["archive", "unarchive"])
def test_archive_actions_return_not_found_problem_for_another_users_item(
    client: TestClient, alice: World, action: str
) -> None:
    """DESIGN.md Status Codes: 404 for not found, including another user's records."""
    response = client.post(f"{PATH}/{alice.item}/{action}")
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


def test_unarchive_documents_its_parent_archived_problem(
    openapi_document: dict[str, Any],
) -> None:
    """DESIGN.md OpenAPI: a problem type with extension members has a schema for each
    resource that returns it.
    """
    assert_documents_problem_schema(
        openapi_document,
        f"{PATH}/{{itemId}}/unarchive",
        "post",
        PARENT_ARCHIVED_ITEM_CATEGORY_TYPE,
        "ItemParentArchivedProblem",
        {"itemCategory": "ItemCategoryReference"},
    )


# ==================
# |   List sizes   |
# ==================


@pytest.mark.parametrize(
    ("params", "expected_states"),
    [
        pytest.param({}, ["active"], id="default"),
        pytest.param({"archived": "false"}, ["active"], id="false"),
        pytest.param({"archived": "true"}, ["archived"], id="true"),
        pytest.param({"archived": "all"}, ["archived", "active"], id="all"),
    ],
)
def test_list_sizes_returns_the_sizes_the_archived_filter_chooses(
    client: TestClient,
    connection: Connection,
    milk_with_size: UUID,
    params: dict[str, str],
    expected_states: list[str],
) -> None:
    """DESIGN.md Lookup Resources: GET /items/{itemId}/sizes lists an item's sizes under
    data, taking ?archived=false|true|all.
    """
    add_size(connection, milk_with_size, "1", "L", archived=True)
    response = client.get(f"{PATH}/{milk_with_size}/sizes", params=params)
    assert response.status_code == 200
    assert with_parsed_page_archive_times(response.json()) == expected_listed_sizes(
        connection, milk_with_size, expected_states
    )


def test_list_sizes_returns_validation_problem_for_an_unknown_archived_filter(
    client: TestClient, milk_with_size: UUID
) -> None:
    """DESIGN.md Conventions: a query parameter's value must be within its allowed
    values.
    """
    response = client.get(
        f"{PATH}/{milk_with_size}/sizes", params={"archived": "maybe"}
    )
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_parameter_validation_problem(
        "archived"
    )


@pytest.mark.usefixtures("dummy_user")
def test_list_sizes_returns_not_found_problem_for_another_users_item(
    client: TestClient, alice: World
) -> None:
    """DESIGN.md Status Codes: 404 for not found, including another user's records."""
    response = client.get(f"{PATH}/{alice.item}/sizes")
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM


@pytest.mark.usefixtures("dummy_user")
def test_list_sizes_returns_not_found_problem_for_a_malformed_id(
    client: TestClient,
) -> None:
    """DESIGN.md Status Codes: 404 for a malformed id in the path."""
    response = client.get(f"{PATH}/not-an-id/sizes")
    problem_body = assert_problem(response, 404)
    assert problem_body == NOT_FOUND_PROBLEM
