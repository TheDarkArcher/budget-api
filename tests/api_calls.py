"""Helpers for tests that call the API: sending requests and checking responses."""

from collections.abc import Callable
from datetime import datetime
from typing import Any
from uuid import UUID

import httpx2
from fastapi.testclient import TestClient

from app.core.dummy_user import DUMMY_USER_ID, DUMMY_USER_NAME

# The dummy user as a response carries it.
EXPECTED_DUMMY_USER = {"id": str(DUMMY_USER_ID), "name": DUMMY_USER_NAME}


def post_record(
    path: str, client: TestClient, body: dict[str, Any], key: str | None = None
) -> httpx2.Response:
    """Create a record at a collection path, sending ``key`` as its Idempotency-Key."""
    headers = {} if key is None else {"Idempotency-Key": key}
    return client.post(path, json=body, headers=headers)


def put_record(
    path: str, client: TestClient, record_id: UUID | str, body: dict[str, Any]
) -> httpx2.Response:
    """Replace the record with the id given under a collection path."""
    return client.put(f"{path}/{record_id}", json=body)


def response_parts(response: httpx2.Response) -> tuple[int, str, bytes]:
    """Return what a replay must repeat: the status, ``Location`` and body."""
    return response.status_code, response.headers["location"], response.content


def with_parsed_archive_time(body: dict[str, Any]) -> dict[str, Any]:
    """Return the body with ``archivedAt`` parsed, to compare it as a time."""
    archived_at = datetime.fromisoformat(body["archivedAt"])
    return {**body, "archivedAt": archived_at}


def with_parsed_page_archive_times(
    body: dict[str, Any],
    parse: Callable[[dict[str, Any]], dict[str, Any]] = with_parsed_archive_time,
) -> dict[str, Any]:
    """Return a list body with each archived row's times parsed by ``parse``."""
    data = [row if row["archivedAt"] is None else parse(row) for row in body["data"]]
    return {**body, "data": data}


def expected_reference(
    record_id: UUID, name: str, archived_at: datetime | None = None
) -> dict[str, Any]:
    """The nested reference to a record, as a response or problem carries it."""
    return {"id": str(record_id), "name": name, "archivedAt": archived_at}


def expected_tag(tag_id: UUID, name: str) -> dict[str, Any]:
    """A tag as a response carries it: only its id and name."""
    return {"id": str(tag_id), "name": name}


def expected_page(
    data: list[dict[str, Any]],
    *,
    page: int = 1,
    page_size: int = 25,
    total_items: int,
    total_pages: int,
) -> dict[str, Any]:
    """The body of one page of a list, holding the records in ``data``.

    The totals are given rather than taken from ``data``, which holds only this
    page's records.
    """
    return {
        "data": data,
        "page": page,
        "pageSize": page_size,
        "totalItems": total_items,
        "totalPages": total_pages,
    }
