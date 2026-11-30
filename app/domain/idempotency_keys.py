"""Stored create requests and responses, for repeats sent with an idempotency key."""

from dataclasses import dataclass


@dataclass(frozen=True)
class StoredResponse:
    """The response a create request received, to send again to a repeat."""

    status: int
    body: str
    location: str


@dataclass(frozen=True)
class StoredRequest:
    """A create request that succeeded, with the response it received."""

    request_hash: str
    response: StoredResponse
