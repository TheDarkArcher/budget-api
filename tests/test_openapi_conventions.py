"""Tests that the committed ``openapi.json`` follows the API's OpenAPI conventions."""

import json
import re
from collections.abc import Iterator
from typing import Any

import pytest

from export_openapi import OPENAPI_PATH

# ============================
# |   Helpers and fixtures   |
# ============================


# The singular of each resource's path segment, for the operation id vocabulary.
SINGULARS = {
    "payees": "Payee",
    "tags": "Tag",
    "transaction-categories": "TransactionCategory",
    "item-categories": "ItemCategory",
    "items": "Item",
    "transactions": "Transaction",
    "sizes": "Size",
}
# Operations outside the vocabulary, named after what they return.
NAMED_BY_HAND = {
    ("get", "/health/live"): "getLiveness",
    ("get", "/health/ready"): "getReadiness",
    ("get", "/api/v1/me"): "getCurrentUser",
    ("get", "/api/v1/transactions/summary"): "getTransactionSummary",
}
ACTIONS = {"archive", "unarchive"}
DOCSTRING_SECTIONS = re.compile(
    r"^\s*(Args|Arguments|Attributes|Returns|Yields|Raises):", re.MULTILINE
)
HTTP_METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
VERSIONED_API_PATH = re.compile(r"^/api/v\d+(/|$)")
CAMEL_CASE = re.compile(r"^[a-z][a-zA-Z0-9]*$")
# Where a name's words split: at hyphens, for headers such as Idempotency-Key,
# and at case changes, keeping acronyms such as URL whole.
TITLE_WORD_BOUNDARIES = re.compile(r"-|(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
PROBLEM_MEDIA_TYPE = "application/problem+json"
SCHEMA_REF_PREFIX = "#/components/schemas/"
# Words a title keeps as they're written, such as units.
WORDS_AS_WRITTEN = {"ms"}
# Names that aren't words, with titles saying what they hold.
TITLES_BY_HAND = {"q": "Search"}

NAME_CONFLICT = "/problems/name-conflict"
ARCHIVED = "/problems/archived"
PARENT_ARCHIVED_ITEM_CATEGORY = "/problems/parent-archived/item-category"
IN_USE_TRANSACTION = "/problems/in-use/transaction"
IN_USE_ITEM_CATEGORY = "/problems/in-use/item-category"
IN_USE_ITEM = "/problems/in-use/item"
VALIDATION = "/problems/validation"
INVALID_REFERENCE = "/problems/invalid-reference"
IDEMPOTENCY_KEY_MISMATCH = "/problems/idempotency-key-mismatch"
# The 409 problem types from the Problems column of Lookup Resources that
# depend on the resource.
IN_USE_TYPES = {
    "payees": {IN_USE_TRANSACTION},
    "tags": set(),
    "transaction-categories": {IN_USE_TRANSACTION, IN_USE_ITEM_CATEGORY},
    "item-categories": {IN_USE_ITEM},
    "items": {IN_USE_TRANSACTION},
}
UNARCHIVE_TYPES = {"items": {PARENT_ARCHIVED_ITEM_CATEGORY}}
# Resources deleted rather than archived, so never archived when updated.
NEVER_ARCHIVED = {"tags"}
# Problem types by their `errors` column in the Problem types table.
TYPES_WITH_ERRORS = [VALIDATION, INVALID_REFERENCE]
TYPES_WITHOUT_ERRORS = [
    NAME_CONFLICT,
    ARCHIVED,
    PARENT_ARCHIVED_ITEM_CATEGORY,
    IN_USE_TRANSACTION,
    IN_USE_ITEM_CATEGORY,
    IN_USE_ITEM,
    IDEMPOTENCY_KEY_MISMATCH,
]
# The advice each problem schema's `type` description gives.
UNKNOWN_TYPE_ADVICE = "as a plain problem, from its `status`, `title` and `detail`"

DOCUMENT: dict[str, Any] = json.loads(OPENAPI_PATH.read_text(encoding="utf-8"))
SCHEMAS: dict[str, Any] = DOCUMENT["components"]["schemas"]
PROBLEM_SCHEMAS = {
    name: schema
    for name, schema in SCHEMAS.items()
    if {"type", "status"} <= set(schema.get("properties", {}))
}
OPERATIONS = [
    pytest.param(method, path, operation, id=f"{method} {path}")
    for path, path_item in DOCUMENT["paths"].items()
    for method, operation in path_item.items()
    if method in HTTP_METHODS
]
OPERATION_TAGS = {
    tag
    for path_item in DOCUMENT["paths"].values()
    for method, operation in path_item.items()
    if method in HTTP_METHODS
    for tag in operation.get("tags", [])
}
DECLARED_TAGS = {tag["name"] for tag in DOCUMENT.get("tags", [])}
CONFLICT_STATUSES = ["409", "422"]
# Request bodies refuse fields they don't declare.
REQUEST_SCHEMAS = [
    name
    for name, schema in SCHEMAS.items()
    if schema.get("additionalProperties") is False
]
NAMED_REQUEST_SCHEMAS = [
    name for name in REQUEST_SCHEMAS if "name" in SCHEMAS[name]["properties"]
]
SEARCH_PATTERNS = [
    pytest.param(parameter["schema"].get("pattern", ""), id=f"{method} {path}")
    for path, path_item in DOCUMENT["paths"].items()
    for method, operation in path_item.items()
    if method in HTTP_METHODS
    for parameter in operation.get("parameters", [])
    if parameter["name"] == "q"
]


def segments(path: str) -> list[str]:
    return VERSIONED_API_PATH.sub("/", path).strip("/").split("/")


def is_collection(path: str) -> bool:
    """Whether a path is a collection, such as /api/v1/payees, not a record."""
    return len(segments(path)) == 1


def operations_of(method: str, *, on_collection: bool = False) -> list[Any]:
    """Return the OPERATIONS cases of a method, only those on a collection if asked."""
    operations = []
    for param in OPERATIONS:
        # Each case's values are (method, path, operation), as OPERATIONS builds them.
        param_method, path, _ = param.values
        if param_method == method and (not on_collection or is_collection(str(path))):
            operations.append(param)
    return operations


def is_placeholder(segment: str) -> bool:
    return segment.startswith("{")


def pascal_case(segment: str) -> str:
    return "".join(word.capitalize() for word in segment.split("-"))


def singular(segment: str) -> str:
    assert segment in SINGULARS, f"add {segment!r} to SINGULARS"
    return SINGULARS[segment]


def expected_operation_id(method: str, path: str) -> str | None:
    if (method, path) in NAMED_BY_HAND:
        return NAMED_BY_HAND[method, path]
    match segments(path), method:
        case [resource], "get":
            return f"list{pascal_case(resource)}"
        case [resource], "post":
            return f"create{singular(resource)}"
        case [resource, record], "get" | "put" | "delete" if is_placeholder(record):
            verb = {"get": "get", "put": "update", "delete": "delete"}[method]
            return f"{verb}{singular(resource)}"
        case [resource, record, action], "post" if (
            is_placeholder(record) and action in ACTIONS
        ):
            return f"{action}{singular(resource)}"
        case [resource, record, subresource], "get" if is_placeholder(record):
            return f"list{singular(resource)}{pascal_case(subresource)}"
    return None


def descriptions(node: Any, location: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "description" and isinstance(value, str):
                yield location, value
            yield from descriptions(value, f"{location}/{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from descriptions(value, f"{location}/{index}")


def expected_problem_statuses(path: str, operation: dict[str, Any]) -> set[str]:
    expected = set()
    if VERSIONED_API_PATH.match(path):
        expected.add("403")
    locations = {parameter["in"] for parameter in operation.get("parameters", [])}
    # A malformed path id returns 404, so only other input can return 422.
    if "path" in locations:
        expected.add("404")
    if locations & {"query", "header"} or "requestBody" in operation:
        expected.add("422")
    return expected


def resolved(schema: dict[str, Any]) -> dict[str, Any]:
    if "$ref" in schema:
        return resolved(SCHEMAS[schema["$ref"].removeprefix(SCHEMA_REF_PREFIX)])
    return schema


def holds_ids(schema: dict[str, Any]) -> bool:
    """Whether a schema, or any schema nested in it, is a uuid."""
    schema = resolved(schema)
    nested = [
        *schema.get("properties", {}).values(),
        *([schema["items"]] if "items" in schema else []),
        *schema.get("anyOf", []),
    ]
    return schema.get("format") == "uuid" or any(map(holds_ids, nested))


def expected_problem_types(
    method: str, path: str, operation: dict[str, Any], status: str
) -> set[str]:
    resource, *rest = segments(path)
    if status == "422":
        if "422" not in expected_problem_statuses(path, operation):
            return set()
        expected = {VALIDATION}
        body = operation.get("requestBody", {}).get("content", {})
        if any(holds_ids(media["schema"]) for media in body.values()):
            expected.add(INVALID_REFERENCE)
        if method == "post" and not rest:
            expected.add(IDEMPOTENCY_KEY_MISMATCH)
        return expected
    match rest, method:
        case [], "post":
            return {NAME_CONFLICT}
        case [_], "put":
            return {NAME_CONFLICT} | (
                set() if resource in NEVER_ARCHIVED else {ARCHIVED}
            )
        case [_], "delete":
            return IN_USE_TYPES[resource]
        case [_, "unarchive"], "post":
            return UNARCHIVE_TYPES.get(resource, set())
    return set()


def problem_type_of(ref: str) -> str:
    schema = SCHEMAS[ref.removeprefix(SCHEMA_REF_PREFIX)]
    problem_type: str = schema["properties"]["type"]["const"]
    return problem_type


def schemas_of_problem_type(problem_type: str) -> dict[str, Any]:
    return {
        name: schema
        for name, schema in PROBLEM_SCHEMAS.items()
        if schema["properties"]["type"].get("const") == problem_type
    }


def documented_problem_types(response: dict[str, Any]) -> set[str]:
    """Return the problem types a response's schema lists.

    A single type is referenced directly; several are listed in a ``oneOf``
    with a discriminator on ``type``.
    """
    schema = response["content"][PROBLEM_MEDIA_TYPE]["schema"]
    if "$ref" in schema:
        return {problem_type_of(schema["$ref"])}
    refs = [branch["$ref"] for branch in schema["oneOf"]]
    assert len(refs) > 1
    expected_discriminator = {
        "propertyName": "type",
        "mapping": {problem_type_of(ref): ref for ref in refs},
    }
    assert schema["discriminator"] == expected_discriminator
    return set(expected_discriminator["mapping"])


def problem_responses() -> list[Any]:
    """Return a case for each operation's 409 and 422, documented or expected."""
    return [
        pytest.param(*param.values, status, id=f"{param.id} {status}")
        for param in OPERATIONS
        for status in CONFLICT_STATUSES
    ]


def expected_title(name: str) -> str:
    if name in TITLES_BY_HAND:
        return TITLES_BY_HAND[name]
    words = [word for word in TITLE_WORD_BOUNDARIES.split(name) if word]
    return " ".join(
        word.lower() if word.lower() in WORDS_AS_WRITTEN else word[0].upper() + word[1:]
        for word in words
    )


def titles() -> Iterator[tuple[str, str, str]]:
    """Yield the location, name and title of every property and parameter."""
    for schema_name, schema in SCHEMAS.items():
        for name, member in schema.get("properties", {}).items():
            if "title" in member:
                yield f"{schema_name}.{name}", name, member["title"]
    for path, path_item in DOCUMENT["paths"].items():
        for method, operation in path_item.items():
            if method not in HTTP_METHODS:
                continue
            for parameter in operation.get("parameters", []):
                name = parameter["name"]
                if "title" in parameter["schema"]:
                    location = f"{method} {path} {name}"
                    yield location, name, parameter["schema"]["title"]


def pattern_of(schema_name: str, member: str) -> str:
    pattern: str = SCHEMAS[schema_name]["properties"][member]["pattern"]
    return pattern


# ==================
# |   Operations   |
# ==================


@pytest.mark.parametrize(("method", "path", "operation"), OPERATIONS)
def test_operation_id_follows_the_vocabulary(
    method: str, path: str, operation: dict[str, Any]
) -> None:
    """DESIGN.md OpenAPI: every operation has an explicit camelCase operationId, a verb
    set by the method and path plus the resource.
    """
    expected = expected_operation_id(method, path)
    assert expected is not None, "no vocabulary rule; name it by hand"
    assert operation.get("operationId") == expected


def test_descriptions_are_written_for_clients() -> None:
    """DESIGN.md OpenAPI: descriptions are written for clients, without docstring
    sections such as Args:.
    """
    with_sections = {
        location: text
        for location, text in descriptions(DOCUMENT)
        if DOCSTRING_SECTIONS.search(text)
    }
    assert with_sections == {}


@pytest.mark.parametrize(
    ("method", "path", "operation"), operations_of("post", on_collection=True)
)
def test_create_declares_201_with_a_location_header(
    method: str, path: str, operation: dict[str, Any]
) -> None:
    """DESIGN.md Status Codes: 201 for created, with a Location header holding the new
    record's path.
    """
    created = operation["responses"].get("201", {}).get("headers", {})
    assert "Location" in created


@pytest.mark.parametrize(
    ("method", "path", "operation"), operations_of("post", on_collection=True)
)
def test_create_location_header_has_an_example_path(
    method: str, path: str, operation: dict[str, Any]
) -> None:
    """DESIGN.md OpenAPI: the Location header on a 201 response has an example of the
    path it holds.
    """
    location = operation["responses"]["201"]["headers"]["Location"]
    assert re.fullmatch(f"{re.escape(path)}/{UUID}", location.get("example", ""))


@pytest.mark.parametrize(("method", "path", "operation"), operations_of("delete"))
def test_delete_declares_204(method: str, path: str, operation: dict[str, Any]) -> None:
    """DESIGN.md Status Codes: 204 for a successful delete."""
    assert "204" in operation["responses"]


@pytest.mark.parametrize(("method", "path", "operation"), OPERATIONS)
def test_path_parameters_are_camel_case(
    method: str, path: str, operation: dict[str, Any]
) -> None:
    """DESIGN.md Conventions: path parameters are camelCase, named as the singular of
    the resource plus Id.
    """
    names = [
        parameter["name"]
        for parameter in operation.get("parameters", [])
        if parameter["in"] == "path"
    ]
    assert [name for name in names if not CAMEL_CASE.match(name)] == []


# =========================
# |   Problem responses   |
# =========================


@pytest.mark.parametrize(("method", "path", "operation"), OPERATIONS)
def test_operation_declares_its_problem_responses(
    method: str, path: str, operation: dict[str, Any]
) -> None:
    """DESIGN.md OpenAPI: each operation's response for a status references the schema
    of the problem type it can return with that status.
    """
    responses = operation["responses"]
    for status in expected_problem_statuses(path, operation):
        content = responses.get(status, {}).get("content", {})
        assert content.keys() == {PROBLEM_MEDIA_TYPE}, status


@pytest.mark.parametrize(("method", "path", "operation", "status"), problem_responses())
def test_problem_response_lists_the_schema_of_each_problem_type(
    method: str, path: str, operation: dict[str, Any], status: str
) -> None:
    """DESIGN.md OpenAPI: a response that can return several problem types lists their
    schemas in a oneOf with a discriminator on type.
    """
    response = operation["responses"].get(status)
    documented = documented_problem_types(response) if response else set()
    assert documented == expected_problem_types(method, path, operation, status)


@pytest.mark.parametrize(("method", "path", "operation", "status"), problem_responses())
def test_problem_response_description_names_its_problem_types(
    method: str, path: str, operation: dict[str, Any], status: str
) -> None:
    """DESIGN.md OpenAPI: a 409 or 422 response's description names each problem type
    the operation can return with that status.
    """
    description = operation["responses"].get(status, {}).get("description", "")
    expected = expected_problem_types(method, path, operation, status)
    unnamed = {
        problem_type
        for problem_type in expected
        if f"`{problem_type}`" not in description
    }
    assert unnamed == set()


def test_problem_type_without_extension_members_has_one_schema() -> None:
    """DESIGN.md OpenAPI: every named problem type has a schema in which type is a
    constant of that problem type.
    """
    members = set(SCHEMAS["Problem"]["properties"])
    plain_types = [
        schema["properties"]["type"]["const"]
        for name, schema in PROBLEM_SCHEMAS.items()
        if name != "Problem" and set(schema["properties"]) <= members
    ]
    expected = [
        ARCHIVED,
        IN_USE_TRANSACTION,
        IN_USE_ITEM_CATEGORY,
        IN_USE_ITEM,
        VALIDATION,
        INVALID_REFERENCE,
        IDEMPOTENCY_KEY_MISMATCH,
    ]
    assert sorted(plain_types) == sorted(expected)


@pytest.mark.parametrize("problem_type", TYPES_WITH_ERRORS)
def test_problem_schema_requires_errors_when_the_type_always_has_them(
    problem_type: str,
) -> None:
    """DESIGN.md OpenAPI: a problem type's schema requires errors when the Problem types
    table marks it Always.
    """
    schemas = schemas_of_problem_type(problem_type)
    assert schemas
    not_required = {
        name for name, schema in schemas.items() if "errors" not in schema["required"]
    }
    assert not_required == set()


@pytest.mark.parametrize("problem_type", TYPES_WITHOUT_ERRORS)
def test_problem_schema_leaves_out_errors_when_the_type_never_has_them(
    problem_type: str,
) -> None:
    """DESIGN.md OpenAPI: a problem type's schema leaves out errors when the Problem
    types table marks it Never.
    """
    schemas = schemas_of_problem_type(problem_type)
    assert schemas
    with_errors = {
        name for name, schema in schemas.items() if "errors" in schema["properties"]
    }
    assert with_errors == set()


def test_plain_problem_schema_has_optional_errors() -> None:
    """DESIGN.md OpenAPI: the plain problem schema has errors as an optional member."""
    schema = SCHEMAS["Problem"]
    assert "errors" in schema["properties"]
    assert "errors" not in schema["required"]


def test_problem_type_description_advises_handling_unknown_types() -> None:
    """DESIGN.md OpenAPI: each problem schema's type description advises clients to
    handle an unlisted type as a plain problem.
    """
    without_advice = {
        name
        for name, schema in PROBLEM_SCHEMAS.items()
        if UNKNOWN_TYPE_ADVICE not in schema["properties"]["type"]["description"]
    }
    assert without_advice == set()


# ==============
# |   Titles   |
# ==============


def test_titles_read_as_words() -> None:
    """DESIGN.md OpenAPI: property and parameter titles are their names as words in
    title case.
    """
    unreadable = {
        location: title
        for location, name, title in titles()
        if title != expected_title(name)
    }
    assert unreadable == {}


# ============
# |   Info   |
# ============


def test_info_has_a_description() -> None:
    """DESIGN.md OpenAPI: the document's info has a description of what the API does."""
    assert DOCUMENT["info"].get("description", "").strip() != ""


# ============
# |   Tags   |
# ============


@pytest.mark.parametrize(("method", "path", "operation"), OPERATIONS)
def test_operation_has_one_tag(
    method: str, path: str, operation: dict[str, Any]
) -> None:
    """DESIGN.md OpenAPI: each operation has one tag."""
    assert len(operation.get("tags", [])) == 1


def test_top_level_tags_list_every_operation_tag() -> None:
    """DESIGN.md OpenAPI: the document's top-level tags list every tag an operation
    uses.
    """
    unlisted = OPERATION_TAGS - DECLARED_TAGS
    assert unlisted == set()


def test_top_level_tags_list_no_other_tags() -> None:
    """DESIGN.md OpenAPI: the document's top-level tags list no tags that no operation
    uses.
    """
    unused = DECLARED_TAGS - OPERATION_TAGS
    assert unused == set()


def test_top_level_tags_have_descriptions() -> None:
    """DESIGN.md OpenAPI: each top-level tag has a description."""
    undescribed = {
        tag["name"]
        for tag in DOCUMENT.get("tags", [])
        if tag.get("description", "").strip() == ""
    }
    assert undescribed == set()


# ===================
# |   Constraints   |
# ===================


@pytest.mark.parametrize("schema_name", NAMED_REQUEST_SCHEMAS)
@pytest.mark.parametrize(
    "name",
    [
        pytest.param(" ", id="space"),
        pytest.param("\t\r\n", id="tab and line breaks"),
        pytest.param("\u00a0\u3000", id="no-break and ideographic spaces"),
        pytest.param("\u0085", id="next line"),
        pytest.param("\u2028", id="line separator"),
    ],
)
def test_name_pattern_doesnt_match_a_name_of_only_whitespace(
    schema_name: str, name: str
) -> None:
    """DESIGN.md OpenAPI: a name's pattern needs at least one character that isn't
    whitespace.
    """
    assert re.search(pattern_of(schema_name, "name"), name) is None


@pytest.mark.parametrize("schema_name", NAMED_REQUEST_SCHEMAS)
@pytest.mark.parametrize(
    "name",
    [
        pytest.param("\x00", id="NUL alone"),
        pytest.param("Mi\x00lk", id="NUL inside a name"),
        pytest.param(" Milk \x00", id="NUL after surrounding whitespace"),
    ],
)
def test_name_pattern_doesnt_match_a_name_with_a_nul_character(
    schema_name: str, name: str
) -> None:
    """DESIGN.md OpenAPI: a name's pattern can't hold a NUL character."""
    assert re.search(pattern_of(schema_name, "name"), name) is None


@pytest.mark.parametrize("schema_name", NAMED_REQUEST_SCHEMAS)
@pytest.mark.parametrize(
    "name",
    [
        pytest.param("  Milk\u3000", id="surrounding whitespace"),
        pytest.param("\ufeff", id="byte order mark"),
        pytest.param("\u001c", id="file separator"),
    ],
)
def test_name_pattern_matches_a_name_with_a_character_the_server_doesnt_trim(
    schema_name: str, name: str
) -> None:
    """DESIGN.md OpenAPI: a pattern checks the value left after trimming, so a name
    needs only one character that isn't whitespace.
    """
    assert re.search(pattern_of(schema_name, "name"), name) is not None


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("0", id="zero"),
        pytest.param(" 0.00 ", id="zero with decimal places"),
        pytest.param("-1", id="negative"),
    ],
)
def test_size_value_pattern_doesnt_match_a_value_that_isnt_positive(
    value: str,
) -> None:
    """DESIGN.md OpenAPI: a size value's pattern requires a value above 0."""
    assert re.search(pattern_of("SizeRequest", "value"), value) is None


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("1.123", id="above one"),
        pytest.param("0.001", id="below one"),
    ],
)
def test_size_value_pattern_doesnt_match_a_value_with_3_decimal_places(
    value: str,
) -> None:
    """DESIGN.md OpenAPI: a size value's pattern checks its limits, at most 2 decimal
    places.
    """
    assert re.search(pattern_of("SizeRequest", "value"), value) is None


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("12345678901", id="eleven whole digits"),
        pytest.param("99999999999.99", id="thirteen digits"),
    ],
)
def test_size_value_pattern_doesnt_match_a_value_with_too_many_digits(
    value: str,
) -> None:
    """DESIGN.md OpenAPI: a size value's pattern checks its limits, at most 12 digits, 2
    of them decimal places.
    """
    assert re.search(pattern_of("SizeRequest", "value"), value) is None


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("1.", id="point without a digit after it"),
        pytest.param(".5", id="point without a digit before it"),
        pytest.param(" ", id="blank"),
    ],
)
def test_size_value_pattern_doesnt_match_a_malformed_value(value: str) -> None:
    """DESIGN.md OpenAPI: a pattern checks the value left after trimming, such as a size
    value.
    """
    assert re.search(pattern_of("SizeRequest", "value"), value) is None


def test_size_value_pattern_matches_the_smallest_value() -> None:
    """DESIGN.md OpenAPI: a size value's pattern requires a value above 0."""
    assert re.search(pattern_of("SizeRequest", "value"), "0.01") is not None


def test_size_value_pattern_matches_the_largest_value() -> None:
    """DESIGN.md OpenAPI: a size value's pattern checks its limits, at most 12 digits, 2
    of them decimal places.
    """
    assert re.search(pattern_of("SizeRequest", "value"), "9999999999.99") is not None


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("500.000", id="trailing zeros"),
        pytest.param("0001", id="leading zeros"),
    ],
)
def test_size_value_pattern_matches_a_value_with_leading_or_trailing_zeros(
    value: str,
) -> None:
    """DESIGN.md OpenAPI: a pattern checks the value that is left, so a size value must
    be above 0 and within its limits.
    """
    assert re.search(pattern_of("SizeRequest", "value"), value) is not None


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(" 500\t", id="space and tab"),
        pytest.param("\u001c5\u0085", id="file separator and next line"),
    ],
)
def test_size_value_pattern_matches_surrounding_whitespace_the_server_trims(
    value: str,
) -> None:
    """DESIGN.md OpenAPI: a pattern allows the surrounding whitespace the server
    trims.
    """
    assert re.search(pattern_of("SizeRequest", "value"), value) is not None


@pytest.mark.parametrize("pattern", SEARCH_PATTERNS)
@pytest.mark.parametrize(
    "text",
    [
        pytest.param("\x00", id="NUL alone"),
        pytest.param("mi\x00lk", id="NUL inside text"),
    ],
)
def test_search_pattern_doesnt_match_text_with_a_nul_character(
    pattern: str, text: str
) -> None:
    """DESIGN.md OpenAPI: a parameter's schema carries the constraints it can express,
    such as ?q= refusing a NUL character.
    """
    assert re.search(pattern, text) is None


@pytest.mark.parametrize("pattern", SEARCH_PATTERNS)
@pytest.mark.parametrize(
    "text",
    [
        pytest.param("", id="blank"),
        pytest.param(" milk ", id="surrounding whitespace"),
    ],
)
def test_search_pattern_matches_text_without_a_nul_character(
    pattern: str, text: str
) -> None:
    """DESIGN.md OpenAPI: a parameter's schema carries the constraints it can express,
    such as ?q= refusing only a NUL character.
    """
    assert re.search(pattern, text) is not None
