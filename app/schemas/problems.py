"""Schemas for problem details (RFC 9457) error responses."""

from typing import Literal

from pydantic import Field
from pydantic.json_schema import SkipJsonSchema

from app.schemas.base import ApiModel


def _is_none(value: object) -> bool:
    """Say whether a member is unset, so it's left out of the response.

    Args:
        value: The member's value.

    Returns:
        Whether the value is `None`.
    """
    return value is None


# A problem type may subclass `ProblemErrorEntry` to add extension members,
# which are sent with their own null values kept.
class ProblemErrorEntry(ApiModel):
    """One problem with a request, located by either `pointer` or `parameter`."""

    detail: str = Field(description="What is wrong, safe to show to the user.")
    # Left out rather than sent as null when unset, so not documented as nullable.
    pointer: str | SkipJsonSchema[None] = Field(
        default=None,
        exclude_if=_is_none,
        description="A JSON Pointer (RFC 6901) into the request body, using its"
        " camelCase names, such as `/lines/1/itemSizeId`. Present when the"
        " problem is in the body.",
    )
    parameter: str | SkipJsonSchema[None] = Field(
        default=None,
        exclude_if=_is_none,
        description="The name of the query or header parameter, as sent,"
        " such as `pageSize`. Present when the problem is in a parameter.",
    )


# `ProblemTypeUri` is a `Literal` of one problem type in a named problem type's
# schema, such as `PayeeNameConflictProblem`, so `openapi.json` documents
# `type` as a constant.
class ProblemBase[ProblemTypeUri: str = str](ApiModel):
    """The members every problem has, without `errors`.

    Named problem types build their schemas on it, adding `errors` only when
    every problem of the type has it.
    """

    type: ProblemTypeUri = Field(
        description="A problem type, used as an identifier: a path-absolute URI"
        " reference such as `/problems/name-conflict` for 409 and 422 responses,"
        " and `about:blank` for every other status. New types can be added, so"
        " handle a type the response doesn't list as a plain problem, from its"
        " `status`, `title` and `detail`.",
    )
    title: str = Field(
        description="A short, fixed summary of the problem type, or the HTTP"
        " status phrase for `about:blank`. For display only; match on `type`."
    )
    status: int = Field(description="The HTTP status code of the response.")
    detail: str = Field(
        description="What went wrong in this request, safe to show to the user."
    )


class Problem(ProblemBase):
    """An error response, sent as `application/problem+json` (RFC 9457)."""

    errors: list[ProblemErrorEntry] | SkipJsonSchema[None] = Field(
        default=None,
        exclude_if=_is_none,
        description="The problems with individual fields or parameters. Present"
        " only when the request had any.",
    )


# Problem types without extension members, shared by every operation that
# returns them. Types with extension members have a schema per resource, such
# as `PayeeNameConflictProblem`.


class ArchivedProblem(ProblemBase[Literal["/problems/archived"]]):
    """A `/problems/archived` problem: the record is archived, so it can't change."""


class InUseTransactionProblem(ProblemBase[Literal["/problems/in-use/transaction"]]):
    """A `/problems/in-use/transaction` problem: a transaction uses the record."""


class InUseItemCategoryProblem(ProblemBase[Literal["/problems/in-use/item-category"]]):
    """A `/problems/in-use/item-category` problem: an active item category is linked."""


class InUseItemProblem(ProblemBase[Literal["/problems/in-use/item"]]):
    """A `/problems/in-use/item` problem: an item uses the record."""


class ValidationProblem(ProblemBase[Literal["/problems/validation"]]):
    """A `/problems/validation` problem: the request is malformed or breaks a rule."""

    errors: list[ProblemErrorEntry] = Field(
        description="The problems with individual fields or parameters."
    )


class InvalidReferenceProblem(ProblemBase[Literal["/problems/invalid-reference"]]):
    """A `/problems/invalid-reference` problem: an id is unknown or archived."""

    errors: list[ProblemErrorEntry] = Field(
        description="The problems with individual fields or parameters."
    )


class IdempotencyKeyMismatchProblem(
    ProblemBase[Literal["/problems/idempotency-key-mismatch"]]
):
    """A `/problems/idempotency-key-mismatch` problem.

    The key was already used with a different request.
    """
