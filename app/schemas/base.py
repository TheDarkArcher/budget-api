"""Base models shared by the API schemas."""

import re

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel
from pydantic.fields import ComputedFieldInfo, FieldInfo

# Words a title keeps as they're written, such as the unit in `latency_ms`.
WORDS_AS_WRITTEN = frozenset({"ms"})


def title_from_name(name: str) -> str:
    """Turn a snake_case or camelCase name into a title, such as "Archived At".

    Args:
        name: The name, such as a field's or its alias.

    Returns:
        The name's words, each with its first letter capitalised, so an
        acronym such as `URL` stays whole, except words kept as they're
        written, such as units.
    """
    words = re.split(r"_|(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", name)
    return " ".join(
        word.lower() if word.lower() in WORDS_AS_WRITTEN else word[0].upper() + word[1:]
        for word in words
    )


def _field_title(name: str, field: FieldInfo | ComputedFieldInfo) -> str:
    """Give a field's JSON schema title, from its name as clients see it.

    Args:
        name: The field's snake_case name.
        field: The field, whose alias is set here only when given explicitly,
            such as `tagId` for `tag_ids`.

    Returns:
        The field's title.
    """
    return title_from_name(field.alias or name)


class ApiModel(BaseModel):
    """Base for API schemas: snake_case in Python, camelCase on the wire."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        field_title_generator=_field_title,
    )


class RequestBody(ApiModel):
    """Base for request bodies, and for the objects nested in them.

    A field the model doesn't declare is refused rather than ignored.
    Response and query parameter models extend `ApiModel`, which ignores
    undeclared fields.
    """

    model_config = ConfigDict(extra="forbid")
