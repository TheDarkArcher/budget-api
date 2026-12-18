"""Field types, helpers and the reference base shared by the API's schemas."""

import re
from collections.abc import Callable, Hashable
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    Field,
    PlainSerializer,
    StringConstraints,
    ValidationError,
    WithJsonSchema,
)
from pydantic_core import InitErrorDetails, PydanticCustomError

from app.domain import references
from app.schemas.base import ApiModel

# ASCII digits only, as `\d` would also match other scripts' digits.
DECIMAL_STRING_PATTERN = r"^[0-9]+(\.[0-9]+)?$"
# The whitespace the server trims, for character classes in patterns, spelt out
# because `\s` differs between Python and the ECMA-262 patterns of JSON Schema.
# Names are trimmed by Pydantic, which removes Unicode's White_Space; decimals by
# `str.strip()`, which also removes U+001C to U+001F.
NAME_WHITESPACE = r"\t-\r \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000"
DECIMAL_WHITESPACE = (
    r"\t-\r\x1c-\x20\x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000"
)
# A quantity the server accepts: above 0, with at most 9 whole digits and
# 3 decimal places besides leading and trailing zeros, and with the whitespace
# the server trims around it. The pattern only documents the limits; the
# type's constraints check them.
QUANTITY_PATTERN = (
    rf"^[{DECIMAL_WHITESPACE}]*"
    r"(0*[1-9][0-9]{0,8}(\.[0-9]{1,3}0*)?|0+\.([1-9][0-9]{0,2}|0[1-9][0-9]?|00[1-9])0*)"
    rf"[{DECIMAL_WHITESPACE}]*$"
)
# A transaction line total the server accepts: 0 or more, with at most 10 whole
# digits and 2 decimal places besides leading and trailing zeros, and with the
# whitespace the server trims around it. The pattern only documents the limits;
# the type's constraints check them.
TRANSACTION_LINE_TOTAL_PATTERN = (
    rf"^[{DECIMAL_WHITESPACE}]*"
    r"0*[0-9]{1,10}(\.[0-9]{1,2}0*)?"
    rf"[{DECIMAL_WHITESPACE}]*$"
)
# The NUL character, which `reject_nul` refuses, for character classes in patterns.
NUL = r"\x00"
# Text without a NUL character.
NUL_FREE_PATTERN = rf"^[^{NUL}]*$"


def reject_nul(value: str) -> str:
    """Check a string holds no NUL character, which PostgreSQL can't store.

    Args:
        value: The string sent in the request.

    Returns:
        The string, unchanged.

    Raises:
        PydanticCustomError: If the string holds a NUL character.
    """
    if "\0" in value:
        raise PydanticCustomError(
            "nul_character", "String should not contain a NUL character"
        )
    return value


def reject_repeats[T: Hashable](values: list[T]) -> list[T]:
    """Check no value in a list repeats an earlier one.

    Pass it as an ``AfterValidator`` on a list field.

    Args:
        values: The list sent in the request.

    Returns:
        The list, unchanged.

    Raises:
        ValidationError: If any value repeats, with an error at each repeat's
            index, after the field's own location.
    """
    seen: set[T] = set()
    errors: list[InitErrorDetails] = []
    for index, value in enumerate(values):
        if value in seen:
            error = PydanticCustomError("repeated", "Value repeats an earlier one")
            errors.append({"type": error, "loc": (index,), "input": value})
        seen.add(value)
    if errors:
        raise ValidationError.from_exception_data("repeated values", errors)
    return values


# The pattern only documents that a name needs a character the server doesn't
# trim and holds no NUL character; `min_length` and `reject_nul` check them.
Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    AfterValidator(reject_nul),
    Field(
        json_schema_extra={
            "pattern": rf"^[{NAME_WHITESPACE}]*[^{NAME_WHITESPACE}{NUL}][^{NUL}]*$"
        }
    ),
]


def _none_if_empty(value: str) -> str | None:
    """Turn a string that is empty after trimming into ``None``.

    Args:
        value: The trimmed string sent in the request.

    Returns:
        The string, or ``None`` if it is empty.
    """
    return value or None


# Use as `Notes | None`: notes that are empty after trimming become `None`.
# The pattern only documents that notes hold no NUL character; `reject_nul`
# checks it.
Notes = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=1000),
    AfterValidator(reject_nul),
    AfterValidator(_none_if_empty),
    Field(json_schema_extra={"pattern": NUL_FREE_PATTERN}),
]


def _parse_decimal_string(value: Any) -> str | Decimal:
    """Check a request's decimal is a plain decimal string and trim it.

    A `Decimal` from Python code, such as a stored value, is passed through.

    Args:
        value: The value sent in the request, or a `Decimal`.

    Returns:
        The trimmed string, for Pydantic to parse as a `Decimal`, or the
        `Decimal` unchanged.

    Raises:
        PydanticCustomError: If the value isn't a `Decimal` or a string of
            digits with an optional decimal point and a digit on each side.
    """
    if isinstance(value, Decimal):
        return value
    if isinstance(value, str):
        trimmed = value.strip()
        if re.fullmatch(DECIMAL_STRING_PATTERN, trimmed):
            return trimmed
    raise PydanticCustomError(
        "decimal_string",
        'Input should be a decimal number as a string, such as "3.5"',
    )


def _format_decimal(value: Decimal) -> str:
    """Format a decimal for a response, without trailing zeros.

    Args:
        value: The decimal to format.

    Returns:
        The decimal in fixed-point notation, such as `"500"` or `"1.35"`.
    """
    return f"{value.normalize():f}"


def _format_money(value: Decimal) -> str:
    """Format an amount of money for a response, with 2 decimal places.

    Args:
        value: The amount to format.

    Returns:
        The amount in fixed-point notation, such as `"3.50"` or `"-12.00"`.
    """
    return f"{value:.2f}"


def drop_null_branch(schema: dict[str, Any]) -> None:
    """Remove the null branch from an optional query parameter's JSON schema.

    A query parameter can't be sent as null, only left out, so the schema
    offers just the value's own type. Pass it as a field's
    ``json_schema_extra``; validation still accepts the default ``None``.

    Args:
        schema: The field's JSON schema, changed in place.
    """
    (value_schema,) = [
        branch for branch in schema.pop("anyOf") if branch != {"type": "null"}
    ]
    # The field's own keys, such as its description, win over the branch's.
    schema.update({**value_schema, **schema})


def extend_descriptions(
    **additions: str,
) -> Callable[[dict[str, Any], type[BaseModel]], None]:
    """Add to the descriptions of a model's inherited fields in its JSON schema.

    Pass the result as the model's ``json_schema_extra``, so it can say more about
    a field than the model it extends does without declaring the field again.

    Args:
        **additions: The text to add to each field's description, by field name.

    Returns:
        A function that adds the text to the model's JSON schema, changing it in
        place.
    """

    def extend(schema: dict[str, Any], model: type[BaseModel]) -> None:
        for name, addition in additions.items():
            field_schema = schema["properties"][model.model_fields[name].alias]
            field_schema["description"] += f" {addition}"

    return extend


# Limits, such as a size value's, are set with `Field` where the type is used.
DecimalString = Annotated[
    Decimal,
    BeforeValidator(_parse_decimal_string),
    PlainSerializer(_format_decimal, return_type=str, when_used="json"),
    WithJsonSchema(
        {"type": "string", "format": "decimal", "pattern": DECIMAL_STRING_PATTERN}
    ),
]


# An amount of money, such as a total, formatted with 2 decimal places.
Money = Annotated[
    DecimalString,
    PlainSerializer(_format_money, return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "format": "decimal"}),
]


Quantity = Annotated[
    DecimalString,
    Field(
        gt=0,
        max_digits=12,
        decimal_places=3,
        json_schema_extra={"pattern": QUANTITY_PATTERN},
    ),
]


TransactionLineTotal = Annotated[
    Money,
    Field(
        ge=0,
        max_digits=12,
        decimal_places=2,
        json_schema_extra={"pattern": TRANSACTION_LINE_TOTAL_PATTERN},
    ),
]


# Subclass this per resource, such as `PayeeReference`, so each reference has
# its own OpenAPI schema.
class Reference(ApiModel):
    """A related record, nested in another record."""

    id: UUID = Field(description="The record's id.")
    name: str = Field(description="The record's name.")
    archived_at: datetime | None = Field(
        description="When the record was archived, or null while it's active."
    )

    @classmethod
    def from_reference(cls, reference: references.Reference) -> Self:
        """Build the nested reference for a related record.

        Args:
            reference: The related record's reference.

        Returns:
            The related record as a nested reference.
        """
        return cls(
            id=reference.id, name=reference.name, archived_at=reference.archived_at
        )
