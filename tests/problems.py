"""Checks and expected bodies for tests of problem details (RFC 9457)."""

from typing import Any

import pytest
from api_calls import with_parsed_archive_time
from httpx2 import Response

PROBLEM_JSON = "application/problem+json"
# What starts each reference to a schema in ``openapi.json``.
SCHEMA_REF_PREFIX = "#/components/schemas/"
# The API's problem types.
VALIDATION_TYPE = "/problems/validation"
INVALID_REFERENCE_TYPE = "/problems/invalid-reference"
NAME_CONFLICT_TYPE = "/problems/name-conflict"
ARCHIVED_TYPE = "/problems/archived"
PARENT_ARCHIVED_ITEM_CATEGORY_TYPE = "/problems/parent-archived/item-category"
IN_USE_TRANSACTION_TYPE = "/problems/in-use/transaction"
IN_USE_ITEM_TYPE = "/problems/in-use/item"
IN_USE_ITEM_CATEGORY_TYPE = "/problems/in-use/item-category"
IDEMPOTENCY_KEY_MISMATCH_TYPE = "/problems/idempotency-key-mismatch"
# The body of every 404, whether the path is unknown or names no record.
NOT_FOUND_PROBLEM = {
    "type": "about:blank",
    "title": "Not Found",
    "status": 404,
    "detail": "Not Found",
}
# The body of every 403, sent when there is no current user.
FORBIDDEN_PROBLEM = {
    "type": "about:blank",
    "title": "Forbidden",
    "status": 403,
    "detail": "Not authorised",
}
# The body of every 500, whatever went wrong.
INTERNAL_ERROR_PROBLEM = {
    "type": "about:blank",
    "title": "Internal Server Error",
    "status": 500,
    "detail": "An unexpected error occurred.",
}
# The body of every 409 for changing an archived record, whatever the resource.
ARCHIVED_PROBLEM = {
    "type": ARCHIVED_TYPE,
    "title": "Record archived",
    "status": 409,
    "detail": "The record is archived; unarchive it before changing it.",
}
# The body of every 409 for deleting a record a transaction uses.
IN_USE_TRANSACTION_PROBLEM = {
    "type": IN_USE_TRANSACTION_TYPE,
    "title": "In use by a transaction",
    "status": 409,
    "detail": "A transaction uses the record, so it can't be deleted;"
    " archive it instead.",
}
# The body of every 409 for deleting an item category an item uses.
IN_USE_ITEM_PROBLEM = {
    "type": IN_USE_ITEM_TYPE,
    "title": "In use by an item",
    "status": 409,
    "detail": "An item uses the record, so it can't be deleted; archive it instead.",
}
# The body of every 409 for deleting an active transaction category linked to an
# active item category.
IN_USE_ITEM_CATEGORY_PROBLEM = {
    "type": IN_USE_ITEM_CATEGORY_TYPE,
    "title": "Linked to an active item category",
    "status": 409,
    "detail": "The record is linked to an active item category, so it can't be"
    " deleted; unlink it from its item categories first.",
}
# The body of every validation problem, apart from its errors entries.
VALIDATION_PROBLEM = {
    "type": VALIDATION_TYPE,
    "title": "Validation failed",
    "status": 422,
    "detail": "The request isn't valid; see errors for each problem.",
}
# The body of every invalid reference problem, apart from its errors entries.
INVALID_REFERENCE_PROBLEM = {
    "type": INVALID_REFERENCE_TYPE,
    "title": "Invalid reference",
    "status": 422,
    "detail": "The request refers to records that don't exist or are archived;"
    " see errors for each one.",
}


def assert_problem(response: Response, status: int) -> dict[str, Any]:
    """Check the response is a problem with the given status and return its body."""
    assert response.status_code == status
    assert response.headers["content-type"] == PROBLEM_JSON
    body: dict[str, Any] = response.json()
    return body


def assert_exception_logged(caplog: pytest.LogCaptureFixture, text: str) -> None:
    """Check a log record carries an exception whose message contains ``text``."""
    assert any(
        record.exc_info is not None and text in str(record.exc_info[1])
        for record in caplog.records
    )


def assert_documents_problem_schema(
    document: dict[str, Any],
    path: str,
    method: str,
    problem_type: str,
    schema_name: str,
    references: dict[str, str],
) -> None:
    """Check an operation's 409 documents a problem type's schema for its resource.

    ``references`` maps each extension member to the name of the schema it
    references.
    """
    content = documented_problem_content(document, path, method, "409")
    assert content == expected_problem_content((problem_type, schema_name))
    properties = document["components"]["schemas"][schema_name]["properties"]
    assert properties["type"]["const"] == problem_type
    assert {member: properties[member]["$ref"] for member in references} == {
        member: f"{SCHEMA_REF_PREFIX}{schema}" for member, schema in references.items()
    }


def without_error_details(problem_body: dict[str, Any]) -> dict[str, Any]:
    """Check every ``errors`` entry has a detail and return the body without them.

    The details are Pydantic's messages, so tests compare the rest of the body.
    """
    errors = []
    for error in problem_body["errors"]:
        assert isinstance(error.get("detail"), str)
        errors.append({key: value for key, value in error.items() if key != "detail"})
    return {**problem_body, "errors": errors}


def expected_body_validation_problem(*pointers: str) -> dict[str, Any]:
    """The validation problem for errors at these body pointers, details removed."""
    return {
        **VALIDATION_PROBLEM,
        "errors": [{"pointer": pointer} for pointer in pointers],
    }


def expected_parameter_validation_problem(*parameters: str) -> dict[str, Any]:
    """The validation problem for errors in these parameters, details removed."""
    return {
        **VALIDATION_PROBLEM,
        "errors": [{"parameter": parameter} for parameter in parameters],
    }


def expected_parameter_sent_twice_problem(parameter: str) -> dict[str, Any]:
    """The validation problem for a parameter sent more than once, with its detail."""
    return {
        **VALIDATION_PROBLEM,
        "errors": [
            {"detail": "Send this parameter only once.", "parameter": parameter}
        ],
    }


def expected_name_conflict_problem(
    resource: str, existing: dict[str, Any]
) -> dict[str, Any]:
    """The name conflict a resource returns, naming the record that has the name.

    ``existing`` is that record's nested reference, as the response carries it.
    """
    article = "An" if resource[0] in "aeiou" else "A"
    return {
        "type": NAME_CONFLICT_TYPE,
        "title": "Name already in use",
        "status": 409,
        "detail": f"{article} {resource} named '{existing['name']}' already exists.",
        "existing": existing,
    }


def with_parsed_existing_archive_time(problem_body: dict[str, Any]) -> dict[str, Any]:
    """Return a name conflict's body with ``existing``'s ``archivedAt`` parsed.

    The clashing record is archived, so its archive time is compared as a time.
    """
    existing = with_parsed_archive_time(problem_body["existing"])
    return {**problem_body, "existing": existing}


def with_parsed_item_category_archive_time(
    problem_body: dict[str, Any],
) -> dict[str, Any]:
    """Return a problem's body with ``itemCategory``'s ``archivedAt`` parsed.

    The item category is archived, so its archive time is compared as a time.
    """
    item_category = with_parsed_archive_time(problem_body["itemCategory"])
    return {**problem_body, "itemCategory": item_category}


def expected_invalid_reference_problem(*errors: dict[str, str]) -> dict[str, Any]:
    """The invalid reference problem with these ``errors`` entries."""
    return {**INVALID_REFERENCE_PROBLEM, "errors": list(errors)}


def expected_problem_content(*schemas: tuple[str, str]) -> dict[str, Any]:
    """Return a problem response's documented content in ``openapi.json``.

    Each schema is a pair of its problem type and its schema's name. One schema
    is referenced directly; several are listed in a ``oneOf`` with a
    discriminator on ``type``.
    """
    refs = {
        problem_type: f"{SCHEMA_REF_PREFIX}{name}" for problem_type, name in schemas
    }
    if len(refs) == 1:
        [ref] = refs.values()
        schema: dict[str, Any] = {"$ref": ref}
    else:
        schema = {
            "oneOf": [{"$ref": ref} for ref in refs.values()],
            "discriminator": {"propertyName": "type", "mapping": refs},
        }
    return {PROBLEM_JSON: {"schema": schema}}


def documented_problem_content(
    document: dict[str, Any], path: str, method: str, status: str
) -> dict[str, Any]:
    """Return the content ``openapi.json`` documents for an operation's response."""
    response = document["paths"][path][method]["responses"][status]
    content: dict[str, Any] = response["content"]
    return content
