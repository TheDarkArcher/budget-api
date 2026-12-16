"""Schemas for payees."""

from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import Field

from app.domain.payees import Payee
from app.schemas.base import ApiModel, RequestBody
from app.schemas.fields import Name, Reference
from app.schemas.pagination import Page
from app.schemas.problems import ProblemBase


class PayeeRequest(RequestBody):
    """A payee, as a request to create or update one sends it."""

    name: Name = Field(
        description="The payee's name. Surrounding whitespace is trimmed, and it"
        " must then be 1 to 100 characters long, with no NUL character."
    )


class PayeeResponse(ApiModel):
    """A payee, as the API returns it."""

    id: UUID = Field(description="The payee's id.")
    name: str = Field(description="The payee's name.")
    archived_at: datetime | None = Field(
        description="When the payee was archived, or null while it's active."
    )

    @classmethod
    def from_payee(cls, payee: Payee) -> Self:
        """Build the response for a stored payee.

        Args:
            payee: The payee.

        Returns:
            The payee as the API returns it.
        """
        return cls(id=payee.id, name=payee.name, archived_at=payee.archived_at)


class PayeePage(Page[PayeeResponse]):
    """One page of a list of payees."""


class PayeeReference(Reference):
    """A payee, nested in another record or a problem."""

    @classmethod
    def from_payee(cls, payee: Payee) -> Self:
        """Build the reference to a stored payee.

        Args:
            payee: The payee.

        Returns:
            The payee as a nested reference.
        """
        return cls(id=payee.id, name=payee.name, archived_at=payee.archived_at)


class PayeeNameConflictProblem(ProblemBase[Literal["/problems/name-conflict"]]):
    """A `/problems/name-conflict` problem for a payee's name."""

    existing: PayeeReference = Field(
        description="The payee that already has the name, archived or not."
    )
