"""Helpers shared by tests of the API's success responses."""

from datetime import datetime
from typing import Any
from uuid import UUID

import httpx2


def response_parts(response: httpx2.Response) -> tuple[int, str, bytes]:
    """Return what a replay must repeat: the status, ``Location`` and body."""
    return response.status_code, response.headers["location"], response.content


def with_parsed_archive_time(body: dict[str, Any]) -> dict[str, Any]:
    """Return the body with ``archivedAt`` parsed, to compare it as a time."""
    archived_at = datetime.fromisoformat(body["archivedAt"])
    return {**body, "archivedAt": archived_at}


def expected_reference(
    record_id: UUID, name: str, archived_at: datetime | None = None
) -> dict[str, Any]:
    """The nested reference to a record, as a response or problem carries it."""
    return {"id": str(record_id), "name": name, "archivedAt": archived_at}
