"""Tests for paged lists: their parameters, SQL and response."""

from collections.abc import Callable, Iterator
from enum import StrEnum
from typing import Annotated, Any
from uuid import UUID

import pytest
from api_calls import expected_page
from fastapi import APIRouter, FastAPI, Query
from fastapi.testclient import TestClient
from problems import (
    assert_problem,
    expected_parameter_validation_problem,
    without_error_details,
)
from records import add_item, add_item_category, add_payee, add_tag, add_user
from sql import run
from sqlalchemy import Connection, Row, text, tstring

from app.api.dependencies import ConnectionDep, CurrentUserDep
from app.domain.lists import (
    ArchivedFilter,
    LookupResourceCriteria,
    NameSort,
    RecordPage,
    SortOrder,
)
from app.repositories.sql_lists import (
    SQL_NAME_ORDER,
    SQL_NAME_SORTS,
    SQLLookupResourceLists,
)
from app.schemas.base import ApiModel
from app.schemas.pagination import (
    ArchivableLookupResourceParameters,
    LookupResourceParameters,
    Page,
    PageParameters,
)

# ===================
# |   Probe lists   |
# ===================


# The names of the active payees the payees fixture adds, in name order.
PAYEE_NAMES = ["Apple", "banana", "cherry", "Damson", "Elder"]
ITEM_CATEGORY_ORDER = {
    SortOrder.ASC: text("lower(item_category_name), lower(name), id"),
    SortOrder.DESC: text("lower(item_category_name) DESC, lower(name) DESC, id DESC"),
}


class ProbeRecord(ApiModel):
    record_name: str


class ProbeItemSort(StrEnum):
    NAME = "name"
    ITEM_CATEGORY = "itemCategory"


class ProbeItemParameters(LookupResourceParameters[ProbeItemSort]):
    pass


def lookup_resource_criteria[Sort: StrEnum](
    parameters: LookupResourceParameters[Sort], archived: ArchivedFilter
) -> LookupResourceCriteria[Sort]:
    """Build the criteria a list request asked for."""
    return LookupResourceCriteria(
        q=parameters.q,
        archived=archived,
        sort=parameters.sort,
        order=parameters.order,
        page=parameters.page,
        page_size=parameters.page_size,
    )


def probe_page(
    page: RecordPage[Row[Any]], parameters: PageParameters
) -> Page[ProbeRecord]:
    """Return a fetched page of rows as the probe's records."""
    records = [ProbeRecord(record_name=row.name) for row in page.records]
    return Page.build(records, parameters, page.total_items)


def list_payees(
    connection: ConnectionDep,
    user: CurrentUserDep,
    parameters: Annotated[ArchivableLookupResourceParameters, Query()],
) -> Page[ProbeRecord]:
    payees = tstring(
        t"SELECT id, name, archived_at FROM payees WHERE user_id = {user.id}"
    )
    criteria = lookup_resource_criteria(parameters, parameters.archived)
    page = SQLLookupResourceLists(connection, SQL_NAME_SORTS).fetch_page(
        payees, criteria
    )
    return probe_page(page, parameters)


def list_tags(
    connection: ConnectionDep,
    user: CurrentUserDep,
    parameters: Annotated[LookupResourceParameters, Query()],
) -> Page[ProbeRecord]:
    tags = tstring(
        t"SELECT id, name, NULL AS archived_at FROM tags WHERE user_id = {user.id}"
    )
    criteria = lookup_resource_criteria(parameters, ArchivedFilter.ALL)
    page = SQLLookupResourceLists(connection, SQL_NAME_SORTS).fetch_page(tags, criteria)
    return probe_page(page, parameters)


def list_items(
    connection: ConnectionDep,
    user: CurrentUserDep,
    parameters: Annotated[ProbeItemParameters, Query()],
) -> Page[ProbeRecord]:
    items = tstring(t"""
        SELECT
            items.id,
            items.name,
            items.archived_at,
            item_categories.name AS item_category_name
        FROM items
            JOIN item_categories ON item_categories.id = items.item_category_id
        WHERE items.user_id = {user.id}
    """)
    criteria = lookup_resource_criteria(parameters, ArchivedFilter.ALL)
    sorts = {
        ProbeItemSort.NAME: SQL_NAME_ORDER,
        ProbeItemSort.ITEM_CATEGORY: ITEM_CATEGORY_ORDER,
    }
    page = SQLLookupResourceLists(connection, sorts).fetch_page(items, criteria)
    return probe_page(page, parameters)


# ============================
# |   Helpers and fixtures   |
# ============================


def expected_records(names: list[str]) -> list[dict[str, Any]]:
    """The probe's rows for the record names, in order."""
    return [{"recordName": name} for name in names]


@pytest.fixture
def probe_client(
    probe_router: APIRouter, make_app: Callable[[], FastAPI]
) -> Iterator[TestClient]:
    probe_router.add_api_route("/test/payees", list_payees, methods=["GET"])
    probe_router.add_api_route("/test/tags", list_tags, methods=["GET"])
    probe_router.add_api_route("/test/items", list_items, methods=["GET"])

    with TestClient(make_app()) as client:
        yield client


@pytest.fixture
def payees(connection: Connection, dummy_user: UUID) -> None:
    """Payees of the dummy user, in neither name nor case order."""
    for name in ("cherry", "Apple", "banana", "Damson", "Elder"):
        add_payee(connection, dummy_user, name)
    add_payee(connection, dummy_user, "Archived", archived=True)


@pytest.fixture
def search_payees(connection: Connection, dummy_user: UUID) -> None:
    """Payees of the dummy user whose names hold characters a search must match."""
    for name in (
        "Corner Store",
        "CAFÉ",
        "50% Off",
        "snake_case",
        "and/or",
        "back\\slash",
    ):
        add_payee(connection, dummy_user, name)


# ==============
# |   Paging   |
# ==============


def test_list_defaults_to_active_records(
    probe_client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: lists take ?archived=false|true|all, default
    false.
    """
    add_payee(connection, dummy_user, "Corner Store")
    add_payee(connection, dummy_user, "Old Market", archived=True)
    response = probe_client.get("/api/v1/test/payees")
    assert response.status_code == 200
    assert response.json() == expected_page(
        expected_records(["Corner Store"]), total_items=1, total_pages=1
    )


def test_list_defaults_to_name_order_ignoring_case(
    probe_client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: lists are ordered case-insensitively by name,
    ascending, by default.
    """
    for name in ("kiwifruit", "Grape", "fig"):
        add_payee(connection, dummy_user, name)
    response = probe_client.get("/api/v1/test/payees")
    assert response.status_code == 200
    assert response.json() == expected_page(
        expected_records(["fig", "Grape", "kiwifruit"]), total_items=3, total_pages=1
    )


def test_list_defaults_to_the_first_page_of_25(
    probe_client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Conventions: page defaults to 1 and pageSize to 25."""
    names = [f"Payee {number:02}" for number in range(1, 27)]
    for name in names:
        add_payee(connection, dummy_user, name)
    response = probe_client.get("/api/v1/test/payees")
    assert response.status_code == 200
    assert response.json() == expected_page(
        expected_records(names[:25]), total_items=26, total_pages=2
    )


@pytest.mark.usefixtures("payees")
@pytest.mark.parametrize(
    ("page", "expected_names"),
    [
        pytest.param(1, ["Apple", "banana"], id="first page"),
        pytest.param(3, ["Elder"], id="last page"),
    ],
)
def test_page_holds_its_records(
    probe_client: TestClient, page: int, expected_names: list[str]
) -> None:
    """DESIGN.md Conventions: paged endpoints accept page and pageSize."""
    response = probe_client.get(
        "/api/v1/test/payees", params={"page": page, "pageSize": 2}
    )
    assert response.status_code == 200
    assert response.json() == expected_page(
        expected_records(expected_names),
        page=page,
        page_size=2,
        total_items=5,
        total_pages=3,
    )


@pytest.mark.usefixtures("payees")
@pytest.mark.parametrize(
    "page",
    [
        pytest.param(4, id="just past the last page"),
        pytest.param(10**30, id="far past the last page"),
    ],
)
def test_page_past_the_end_returns_an_empty_data_list(
    probe_client: TestClient, page: int
) -> None:
    """DESIGN.md Conventions: a page past the end returns an empty data list."""
    response = probe_client.get(
        "/api/v1/test/payees", params={"page": page, "pageSize": 2}
    )
    assert response.status_code == 200
    assert response.json() == expected_page(
        [],
        page=page,
        page_size=2,
        total_items=5,
        total_pages=3,
    )


@pytest.mark.usefixtures("payees")
def test_last_page_is_full_when_the_total_is_a_multiple_of_the_page_size(
    probe_client: TestClient,
) -> None:
    """DESIGN.md Conventions: totalPages is totalItems divided by pageSize, rounded
    up.
    """
    response = probe_client.get(
        "/api/v1/test/payees", params={"page": 1, "pageSize": 5}
    )
    assert response.status_code == 200
    assert response.json() == expected_page(
        expected_records(PAYEE_NAMES),
        page_size=5,
        total_items=5,
        total_pages=1,
    )


@pytest.mark.usefixtures("dummy_user")
def test_empty_result_has_no_pages(probe_client: TestClient) -> None:
    """DESIGN.md Conventions: an empty result has totalPages 0."""
    response = probe_client.get("/api/v1/test/payees")
    assert response.status_code == 200
    assert response.json() == expected_page([], total_items=0, total_pages=0)


# ===============================
# |   Searching and filtering   |
# ===============================


@pytest.mark.usefixtures("payees")
@pytest.mark.parametrize(
    ("archived", "expected_names", "expected_total_items"),
    [
        pytest.param("false", PAYEE_NAMES, 5, id="false"),
        pytest.param("true", ["Archived"], 1, id="true"),
        pytest.param(
            "all",
            ["Apple", "Archived", "banana", "cherry", "Damson", "Elder"],
            6,
            id="all",
        ),
    ],
)
def test_archived_chooses_which_records_are_listed(
    probe_client: TestClient,
    archived: str,
    expected_names: list[str],
    expected_total_items: int,
) -> None:
    """DESIGN.md Lookup Resources: lists take ?archived=false|true|all, default
    false.
    """
    response = probe_client.get("/api/v1/test/payees", params={"archived": archived})
    assert response.status_code == 200
    assert response.json() == expected_page(
        expected_records(expected_names),
        total_items=expected_total_items,
        total_pages=1,
    )


def test_records_that_are_never_archived_take_no_archived_filter(
    probe_client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: tags take no ?archived=."""
    add_tag(connection, dummy_user, "Snack")
    response = probe_client.get("/api/v1/test/tags", params={"archived": "true"})
    assert response.status_code == 200
    assert response.json() == expected_page(
        expected_records(["Snack"]), total_items=1, total_pages=1
    )


@pytest.mark.usefixtures("search_payees")
@pytest.mark.parametrize(
    ("q", "expected_names"),
    [
        pytest.param("ner st", ["Corner Store"], id="middle of a name"),
        pytest.param("%", ["50% Off"], id="percent sign"),
        pytest.param("_", ["snake_case"], id="underscore"),
        pytest.param("/", ["and/or"], id="slash"),
        pytest.param("\\", ["back\\slash"], id="backslash"),
        pytest.param("missing", [], id="no match"),
    ],
)
def test_q_matches_names_that_contain_it(
    probe_client: TestClient, q: str, expected_names: list[str]
) -> None:
    """DESIGN.md Lookup Resources: ?q= searches names, matching any name that contains
    it.
    """
    response = probe_client.get("/api/v1/test/payees", params={"q": q})
    assert response.status_code == 200
    assert response.json() == expected_page(
        expected_records(expected_names),
        total_items=len(expected_names),
        total_pages=1 if expected_names else 0,
    )


@pytest.mark.usefixtures("search_payees")
@pytest.mark.parametrize(
    ("q", "expected_name"),
    [
        pytest.param("CORNER", "Corner Store", id="different case"),
        pytest.param("é", "CAFÉ", id="accented letter"),
    ],
)
def test_q_matches_names_ignoring_case(
    probe_client: TestClient, q: str, expected_name: str
) -> None:
    """DESIGN.md Lookup Resources: ?q= searches names, ignoring case."""
    response = probe_client.get("/api/v1/test/payees", params={"q": q})
    assert response.status_code == 200
    assert response.json() == expected_page(
        expected_records([expected_name]), total_items=1, total_pages=1
    )


@pytest.mark.usefixtures("search_payees")
def test_q_is_trimmed(probe_client: TestClient) -> None:
    """DESIGN.md Lookup Resources: ?q= is trimmed."""
    response = probe_client.get("/api/v1/test/payees", params={"q": "  corner \t"})
    assert response.status_code == 200
    assert response.json() == expected_page(
        expected_records(["Corner Store"]), total_items=1, total_pages=1
    )


@pytest.mark.usefixtures("dummy_user")
def test_q_within_its_length_is_accepted(probe_client: TestClient) -> None:
    """DESIGN.md Lookup Resources: ?q= is at most 100 characters after trimming."""
    response = probe_client.get("/api/v1/test/payees", params={"q": f" {'x' * 100} "})
    assert response.status_code == 200
    assert response.json() == expected_page([], total_items=0, total_pages=0)


@pytest.mark.usefixtures("payees")
@pytest.mark.parametrize(
    "q", [pytest.param("", id="empty"), pytest.param("   ", id="spaces")]
)
def test_blank_q_is_ignored(probe_client: TestClient, q: str) -> None:
    """DESIGN.md Lookup Resources: ?q= is ignored when blank."""
    response = probe_client.get("/api/v1/test/payees", params={"q": q})
    assert response.status_code == 200
    assert response.json() == expected_page(
        expected_records(PAYEE_NAMES),
        total_items=5,
        total_pages=1,
    )


# ===============
# |   Sorting   |
# ===============


def test_order_desc_lists_names_in_reverse(
    probe_client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: lists take ?sort= and ?order=asc|desc."""
    for name in ("lime", "Mango", "nectarine"):
        add_payee(connection, dummy_user, name)
    response = probe_client.get(
        "/api/v1/test/payees", params={"sort": "name", "order": "desc"}
    )
    assert response.status_code == 200
    assert response.json() == expected_page(
        expected_records(["nectarine", "Mango", "lime"]),
        total_items=3,
        total_pages=1,
    )


def test_equal_sort_keys_are_ordered_by_id_in_the_same_order(
    connection: Connection,
) -> None:
    """DESIGN.md Lookup Resources: lists break ties by id in the same order."""
    # One user's names are unique, so the tie is between two users' payees.
    for payee_id, name in (("b", "SAME"), ("a", "same")):
        payee = UUID(f"00000000-0000-7000-8000-00000000000{payee_id}")
        user = add_user(connection, name)
        run(
            connection,
            tstring(t"""
                INSERT INTO payees (id, user_id, name)
                VALUES ({payee}, {user}, {name})
            """),
        )

    everyones_payees = tstring(t"SELECT id, name, archived_at FROM payees")
    lists = SQLLookupResourceLists(connection, SQL_NAME_SORTS)

    def listed_names(order: SortOrder, page: int = 1, page_size: int = 2) -> list[str]:
        criteria = LookupResourceCriteria(
            q="",
            archived=ArchivedFilter.ALL,
            sort=NameSort.NAME,
            order=order,
            page=page,
            page_size=page_size,
        )
        fetched = lists.fetch_page(everyones_payees, criteria)
        return [row.name for row in fetched.records]

    assert listed_names(SortOrder.ASC) == ["same", "SAME"]
    assert listed_names(SortOrder.DESC) == ["SAME", "same"]
    assert listed_names(SortOrder.ASC, page=1, page_size=1) == ["same"]
    assert listed_names(SortOrder.ASC, page=2, page_size=1) == ["SAME"]


def test_order_reverses_every_key_of_a_sort(
    probe_client: TestClient, connection: Connection, dummy_user: UUID
) -> None:
    """DESIGN.md Lookup Resources: lists take ?order=asc|desc."""
    for category, items in (("pantry", ("Zest", "rice")), ("Bakery", ("Bread",))):
        category_id = add_item_category(connection, dummy_user, category)
        for item in items:
            add_item(connection, dummy_user, category_id, item)
    ascending = probe_client.get("/api/v1/test/items", params={"sort": "itemCategory"})
    assert ascending.status_code == 200
    assert ascending.json() == expected_page(
        expected_records(["Bread", "rice", "Zest"]), total_items=3, total_pages=1
    )
    descending = probe_client.get(
        "/api/v1/test/items", params={"sort": "itemCategory", "order": "desc"}
    )
    assert descending.status_code == 200
    assert descending.json() == expected_page(
        expected_records(["Zest", "rice", "Bread"]), total_items=3, total_pages=1
    )


# ==========================
# |   Allowed parameters   |
# ==========================


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize(
    ("parameter", "value"),
    [
        pytest.param("q", "x" * 101, id="q too long"),
        pytest.param("q", "nul\x00", id="q with a nul"),
        pytest.param("archived", "maybe", id="archived not a choice"),
        pytest.param("archived", "", id="archived empty"),
        pytest.param("sort", "archivedAt", id="sort key not offered"),
        pytest.param("sort", "itemCategory", id="sort only for items"),
        pytest.param("order", "up", id="order not a choice"),
        pytest.param("order", "DESC", id="order in capitals"),
        pytest.param("page", "0", id="page zero"),
        pytest.param("page", "-1", id="page negative"),
        pytest.param("page", "first", id="page not a number"),
        pytest.param("pageSize", "0", id="pageSize zero"),
        pytest.param("pageSize", "201", id="pageSize over the limit"),
        pytest.param("pageSize", "many", id="pageSize not a number"),
    ],
)
def test_parameter_outside_its_allowed_values_returns_validation_problem(
    probe_client: TestClient, parameter: str, value: str
) -> None:
    """DESIGN.md Conventions: a query parameter's value must be within its allowed
    values or limits.
    """
    response = probe_client.get("/api/v1/test/payees", params={parameter: value})
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_parameter_validation_problem(
        parameter
    )


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize("page_size", [1, 200])
def test_page_size_accepts_its_limits(probe_client: TestClient, page_size: int) -> None:
    """DESIGN.md Conventions: pageSize is from 1 to 200."""
    response = probe_client.get("/api/v1/test/payees", params={"pageSize": page_size})
    assert response.status_code == 200
    assert response.json() == expected_page(
        [], page_size=page_size, total_items=0, total_pages=0
    )


@pytest.mark.usefixtures("dummy_user")
def test_snake_case_parameter_name_is_ignored(probe_client: TestClient) -> None:
    """DESIGN.md Conventions: a query parameter the endpoint doesn't declare is
    ignored.
    """
    response = probe_client.get("/api/v1/test/payees", params={"page_size": 5})
    assert response.status_code == 200
    assert response.json() == expected_page([], total_items=0, total_pages=0)
