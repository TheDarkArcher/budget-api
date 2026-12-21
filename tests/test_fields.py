"""Tests for the shared field types and reference base in ``app.schemas.fields``."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from problems import (
    assert_problem,
    expected_body_validation_problem,
    without_error_details,
)

from app.schemas.base import ApiModel
from app.schemas.fields import (
    DecimalString,
    Money,
    Name,
    Notes,
    Quantity,
    Reference,
    TransactionLineTotal,
)

# ====================
# |   Probe fields   |
# ====================


ACTIVE_ID = UUID("00000000-0000-7000-8000-00000000000a")
ARCHIVED_ID = UUID("00000000-0000-7000-8000-00000000000b")
REFERENCE_ARCHIVED_AT = datetime(2026, 11, 24, 9, 30, tzinfo=UTC)
VALID_BODY = {"name": "Corner Store", "value": "500"}
VALID_TRANSACTION_LINE = {"quantity": "1", "lineTotal": "1.00"}


class ProbeFields(ApiModel):
    name: Name
    value: DecimalString


class ProbeNotes(ApiModel):
    notes: Notes | None = None


class ProbeTransactionLine(ApiModel):
    quantity: Quantity
    line_total: TransactionLineTotal


class ProbeMoney(ApiModel):
    amount: Money


class ProbeReference(Reference):
    pass


def echo_fields(body: ProbeFields) -> ProbeFields:
    return body


def get_stored_fields() -> ProbeFields:
    return ProbeFields(name="Corner Store", value=Decimal("500.00"))


def echo_notes(body: ProbeNotes) -> ProbeNotes:
    return body


def echo_transaction_line(body: ProbeTransactionLine) -> ProbeTransactionLine:
    return body


def get_money(value: str) -> ProbeMoney:
    return ProbeMoney(amount=Decimal(value))


def list_references() -> list[ProbeReference]:
    return [
        ProbeReference(id=ACTIVE_ID, name="Corner Store", archived_at=None),
        ProbeReference(
            id=ARCHIVED_ID, name="Old Market", archived_at=REFERENCE_ARCHIVED_AT
        ),
    ]


# ============================
# |   Helpers and fixtures   |
# ============================


def accepted_line_body(client: TestClient, field: str, sent: str) -> dict[str, Any]:
    """Send a transaction line with the field's value and return the accepted body."""
    response = client.post(
        "/api/v1/test/transaction-lines",
        json={**VALID_TRANSACTION_LINE, field: sent},
    )
    assert response.status_code == 200
    body: dict[str, Any] = response.json()
    return body


def refused_line_problem(client: TestClient, field: str, sent: str) -> dict[str, Any]:
    """Send a transaction line with the field's value and return the problem it got.

    The problem is checked to be a 422 and returned without Pydantic's details.
    """
    response = client.post(
        "/api/v1/test/transaction-lines",
        json={**VALID_TRANSACTION_LINE, field: sent},
    )
    return without_error_details(assert_problem(response, 422))


@pytest.fixture
def probe_client(
    probe_router: APIRouter, make_app: Callable[[], FastAPI]
) -> Iterator[TestClient]:
    probe_router.add_api_route("/test/fields", echo_fields, methods=["POST"])
    probe_router.add_api_route("/test/fields", get_stored_fields, methods=["GET"])
    probe_router.add_api_route("/test/notes", echo_notes, methods=["POST"])
    probe_router.add_api_route(
        "/test/transaction-lines", echo_transaction_line, methods=["POST"]
    )
    probe_router.add_api_route("/test/money", get_money, methods=["GET"])
    probe_router.add_api_route("/test/references", list_references, methods=["GET"])

    with TestClient(make_app()) as client:
        yield client


# =============
# |   Names   |
# =============


@pytest.mark.usefixtures("dummy_user")
def test_name_is_trimmed(probe_client: TestClient) -> None:
    """DESIGN.md Conventions: names are trimmed of surrounding whitespace."""
    response = probe_client.post(
        "/api/v1/test/fields", json={**VALID_BODY, "name": "  Corner Store \t"}
    )
    assert response.status_code == 200
    assert response.json() == {**VALID_BODY, "name": "Corner Store"}


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize(
    ("sent", "expected"),
    [
        pytest.param("x", "x", id="shortest"),
        pytest.param(f" {'x' * 100} ", "x" * 100, id="longest after trimming"),
    ],
)
def test_name_within_its_length_is_accepted(
    probe_client: TestClient, sent: str, expected: str
) -> None:
    """DESIGN.md Conventions: names are 1 to 100 characters long after trimming."""
    response = probe_client.post(
        "/api/v1/test/fields", json={**VALID_BODY, "name": sent}
    )
    assert response.status_code == 200
    assert response.json() == {**VALID_BODY, "name": expected}


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize(
    "sent",
    [
        pytest.param("", id="empty"),
        pytest.param("   ", id="spaces"),
        pytest.param("x" * 101, id="too long"),
    ],
)
def test_name_outside_its_length_after_trimming_returns_validation_problem(
    probe_client: TestClient, sent: str
) -> None:
    """DESIGN.md Conventions: names are 1 to 100 characters long after trimming."""
    response = probe_client.post(
        "/api/v1/test/fields", json={**VALID_BODY, "name": sent}
    )
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/name"
    )


@pytest.mark.usefixtures("dummy_user")
def test_name_with_a_nul_character_returns_validation_problem(
    probe_client: TestClient,
) -> None:
    """DESIGN.md Conventions: names can't contain a NUL character."""
    response = probe_client.post(
        "/api/v1/test/fields", json={**VALID_BODY, "name": "Corner\x00Store"}
    )
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/name"
    )


# =============
# |   Notes   |
# =============


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize(
    ("sent", "expected"),
    [
        pytest.param("  loose \t", "loose", id="surrounding spaces and tab"),
        pytest.param("\nloose\r\n", "loose", id="surrounding line breaks"),
        pytest.param(
            " loose  change\non the counter ",
            "loose  change\non the counter",
            id="inner whitespace kept",
        ),
    ],
)
def test_notes_are_trimmed(probe_client: TestClient, sent: str, expected: str) -> None:
    """DESIGN.md Conventions: notes are trimmed of surrounding whitespace."""
    response = probe_client.post("/api/v1/test/notes", json={"notes": sent})
    assert response.status_code == 200
    assert response.json() == {"notes": expected}


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize(
    "notes",
    [
        pytest.param("", id="empty"),
        pytest.param(" \t\n", id="whitespace"),
    ],
)
def test_notes_empty_after_trimming_are_null(
    probe_client: TestClient, notes: str
) -> None:
    """DESIGN.md Conventions: a note that is empty after trimming is saved as null."""
    response = probe_client.post("/api/v1/test/notes", json={"notes": notes})
    assert response.status_code == 200
    assert response.json() == {"notes": None}


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize(
    ("sent", "expected"),
    [
        pytest.param("x" * 1000, "x" * 1000, id="longest"),
        pytest.param(f" {'x' * 1000} ", "x" * 1000, id="longest after trimming"),
    ],
)
def test_notes_within_their_length_are_accepted(
    probe_client: TestClient, sent: str, expected: str
) -> None:
    """DESIGN.md Conventions: notes are at most 1000 characters long."""
    response = probe_client.post("/api/v1/test/notes", json={"notes": sent})
    assert response.status_code == 200
    assert response.json() == {"notes": expected}


@pytest.mark.usefixtures("dummy_user")
def test_notes_too_long_returns_validation_problem(probe_client: TestClient) -> None:
    """DESIGN.md Conventions: notes are at most 1000 characters long."""
    response = probe_client.post("/api/v1/test/notes", json={"notes": "x" * 1001})
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/notes"
    )


@pytest.mark.usefixtures("dummy_user")
def test_notes_with_a_nul_character_returns_validation_problem(
    probe_client: TestClient,
) -> None:
    """DESIGN.md Conventions: notes can't contain a NUL character."""
    response = probe_client.post(
        "/api/v1/test/notes", json={"notes": "loose\x00change"}
    )
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/notes"
    )


# =======================
# |   Decimal strings   |
# =======================


@pytest.mark.usefixtures("dummy_user")
def test_decimal_string_is_trimmed(probe_client: TestClient) -> None:
    """DESIGN.md Conventions: a request's decimal string is trimmed of surrounding
    whitespace.
    """
    response = probe_client.post(
        "/api/v1/test/fields", json={**VALID_BODY, "value": " \t12.5 "}
    )
    assert response.status_code == 200
    assert response.json() == {**VALID_BODY, "value": "12.5"}


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize(
    ("sent", "expected"),
    [
        pytest.param("500.0", "500", id="zero after the point"),
        pytest.param("1.350", "1.35", id="trailing zero"),
        pytest.param("3.5", "3.5", id="no trailing zero"),
        pytest.param("0.00", "0", id="zero with decimal places"),
        pytest.param("1000", "1000", id="whole number keeps its zeros"),
    ],
)
def test_decimal_string_is_returned_without_trailing_zeros(
    probe_client: TestClient, sent: str, expected: str
) -> None:
    """DESIGN.md Conventions: responses drop trailing zeros from decimal numbers other
    than money.
    """
    response = probe_client.post(
        "/api/v1/test/fields", json={**VALID_BODY, "value": sent}
    )
    assert response.status_code == 200
    assert response.json() == {**VALID_BODY, "value": expected}


@pytest.mark.usefixtures("dummy_user")
def test_decimal_string_is_returned_without_leading_zeros(
    probe_client: TestClient,
) -> None:
    """DESIGN.md Conventions: responses drop leading zeros from every decimal number."""
    response = probe_client.post(
        "/api/v1/test/fields", json={**VALID_BODY, "value": "007"}
    )
    assert response.status_code == 200
    assert response.json() == {**VALID_BODY, "value": "7"}


@pytest.mark.usefixtures("dummy_user")
def test_stored_decimal_is_returned_as_a_string_without_trailing_zeros(
    probe_client: TestClient,
) -> None:
    """DESIGN.md Conventions: responses drop trailing zeros from all other decimal
    numbers, such as "500".
    """
    response = probe_client.get("/api/v1/test/fields")
    assert response.status_code == 200
    assert response.json() == {**VALID_BODY, "value": "500"}


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize(
    "sent",
    [
        pytest.param(500, id="integer"),
        pytest.param(3.5, id="float"),
        pytest.param(None, id="null"),
        pytest.param("", id="empty"),
        pytest.param(" ", id="space"),
        pytest.param("1.", id="no digit after the point"),
        pytest.param(".5", id="no digit before the point"),
        pytest.param("-1", id="minus sign"),
        pytest.param("+1", id="plus sign"),
        pytest.param("1e3", id="exponent"),
        pytest.param("1,5", id="comma"),
        pytest.param("1 000", id="space between digits"),
        pytest.param("NaN", id="not a number"),
        pytest.param("Infinity", id="infinity"),
        pytest.param("٣", id="non-ASCII digit"),
    ],
)
def test_decimal_that_is_not_a_plain_decimal_string_returns_validation_problem(
    probe_client: TestClient, sent: Any
) -> None:
    """DESIGN.md Conventions: a decimal is a JSON string holding only digits and an
    optional decimal point with a digit on each side.
    """
    response = probe_client.post(
        "/api/v1/test/fields", json={**VALID_BODY, "value": sent}
    )
    problem_body = assert_problem(response, 422)
    assert without_error_details(problem_body) == expected_body_validation_problem(
        "/value"
    )


# =============
# |   Money   |
# =============


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        pytest.param("5", "5.00", id="no decimal places"),
        pytest.param("6.2", "6.20", id="one decimal place"),
        pytest.param("12.34", "12.34", id="two decimal places"),
        pytest.param("0", "0.00", id="zero"),
        pytest.param("-3", "-3.00", id="negative"),
    ],
)
def test_money_is_returned_with_two_decimal_places(
    probe_client: TestClient, stored: str, expected: str
) -> None:
    """DESIGN.md Conventions: responses always format money with 2 decimal places."""
    response = probe_client.get("/api/v1/test/money", params={"value": stored})
    assert response.status_code == 200
    assert response.json() == {"amount": expected}


# ==================
# |   Quantities   |
# ==================


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize(
    ("sent", "expected"),
    [
        pytest.param("1.350", "1.35", id="trailing zero"),
        pytest.param("1.500", "1.5", id="two trailing zeros"),
        pytest.param("2.000", "2", id="whole number with decimal places"),
    ],
)
def test_quantity_is_returned_without_trailing_zeros(
    probe_client: TestClient, sent: str, expected: str
) -> None:
    """DESIGN.md Conventions: responses drop trailing zeros from decimal numbers other
    than money, such as quantities.
    """
    response = probe_client.post(
        "/api/v1/test/transaction-lines",
        json={**VALID_TRANSACTION_LINE, "quantity": sent},
    )
    assert response.status_code == 200
    assert response.json() == {**VALID_TRANSACTION_LINE, "quantity": expected}


@pytest.mark.usefixtures("dummy_user")
def test_quantity_with_3_decimal_places_is_accepted(probe_client: TestClient) -> None:
    """DESIGN.md Line Items: quantity has at most 3 decimal places."""
    body = accepted_line_body(probe_client, "quantity", "0.001")
    assert body == {**VALID_TRANSACTION_LINE, "quantity": "0.001"}


@pytest.mark.usefixtures("dummy_user")
def test_quantity_with_12_digits_is_accepted(probe_client: TestClient) -> None:
    """DESIGN.md Line Items: quantity has at most 12 digits, 3 of them decimal
    places.
    """
    body = accepted_line_body(probe_client, "quantity", "999999999.999")
    assert body == {**VALID_TRANSACTION_LINE, "quantity": "999999999.999"}


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize(
    "sent",
    [
        pytest.param("0", id="zero"),
        pytest.param("0.000", id="zero with decimal places"),
    ],
)
def test_quantity_that_isnt_positive_returns_validation_problem(
    probe_client: TestClient, sent: str
) -> None:
    """DESIGN.md Line Items: quantity is always positive."""
    problem_body = refused_line_problem(probe_client, "quantity", sent)
    assert problem_body == expected_body_validation_problem("/quantity")


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize(
    "sent",
    [
        pytest.param("0.0001", id="below one"),
        pytest.param("1.0001", id="above one"),
    ],
)
def test_quantity_with_more_than_3_decimal_places_returns_validation_problem(
    probe_client: TestClient, sent: str
) -> None:
    """DESIGN.md Line Items: quantity has at most 3 decimal places."""
    problem_body = refused_line_problem(probe_client, "quantity", sent)
    assert problem_body == expected_body_validation_problem("/quantity")


@pytest.mark.usefixtures("dummy_user")
def test_quantity_with_more_than_12_digits_returns_validation_problem(
    probe_client: TestClient,
) -> None:
    """DESIGN.md Line Items: quantity has at most 12 digits, 3 of them decimal
    places.
    """
    problem_body = refused_line_problem(probe_client, "quantity", "1000000000")
    assert problem_body == expected_body_validation_problem("/quantity")


# ===================
# |   Line totals   |
# ===================


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize(
    ("sent", "expected"),
    [
        pytest.param("4", "4.00", id="no decimal places"),
        pytest.param("3.5", "3.50", id="one decimal place"),
        pytest.param("2.700", "2.70", id="trailing zero"),
    ],
)
def test_line_total_is_returned_with_two_decimal_places(
    probe_client: TestClient, sent: str, expected: str
) -> None:
    """DESIGN.md Conventions: responses always format money, such as a line total, with
    2 decimal places.
    """
    response = probe_client.post(
        "/api/v1/test/transaction-lines",
        json={**VALID_TRANSACTION_LINE, "lineTotal": sent},
    )
    assert response.status_code == 200
    assert response.json() == {**VALID_TRANSACTION_LINE, "lineTotal": expected}


@pytest.mark.usefixtures("dummy_user")
def test_line_total_of_zero_is_accepted(probe_client: TestClient) -> None:
    """DESIGN.md Line Items: a line total is zero or more, so a free item can be
    recorded.
    """
    body = accepted_line_body(probe_client, "lineTotal", "0.00")
    assert body == {**VALID_TRANSACTION_LINE, "lineTotal": "0.00"}


@pytest.mark.usefixtures("dummy_user")
def test_line_total_with_12_digits_is_accepted(probe_client: TestClient) -> None:
    """DESIGN.md Line Items: a line total has at most 12 digits, 2 of them decimal
    places.
    """
    body = accepted_line_body(probe_client, "lineTotal", "9999999999.99")
    assert body == {**VALID_TRANSACTION_LINE, "lineTotal": "9999999999.99"}


@pytest.mark.usefixtures("dummy_user")
@pytest.mark.parametrize(
    "sent",
    [
        pytest.param("0.001", id="below one"),
        pytest.param("1.005", id="above one"),
    ],
)
def test_line_total_with_more_than_2_decimal_places_returns_validation_problem(
    probe_client: TestClient, sent: str
) -> None:
    """DESIGN.md Line Items: a line total has at most 2 decimal places."""
    problem_body = refused_line_problem(probe_client, "lineTotal", sent)
    assert problem_body == expected_body_validation_problem("/lineTotal")


@pytest.mark.usefixtures("dummy_user")
def test_line_total_with_more_than_12_digits_returns_validation_problem(
    probe_client: TestClient,
) -> None:
    """DESIGN.md Line Items: a line total has at most 12 digits, 2 of them decimal
    places.
    """
    problem_body = refused_line_problem(probe_client, "lineTotal", "10000000000")
    assert problem_body == expected_body_validation_problem("/lineTotal")


# ==================
# |   References   |
# ==================


@pytest.mark.usefixtures("dummy_user")
def test_reference_carries_id_name_and_archive_time(probe_client: TestClient) -> None:
    """DESIGN.md Lookup Resources: related records are nested as references, objects
    with id, name and archivedAt.
    """
    response = probe_client.get("/api/v1/test/references")
    assert response.status_code == 200
    assert response.json() == [
        {"id": str(ACTIVE_ID), "name": "Corner Store", "archivedAt": None},
        {
            "id": str(ARCHIVED_ID),
            "name": "Old Market",
            "archivedAt": "2026-11-24T09:30:00Z",
        },
    ]
