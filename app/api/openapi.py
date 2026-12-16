"""Documentation of the API's error responses in its OpenAPI document."""

import operator
from functools import reduce
from typing import Annotated, Any

from pydantic import Field

from app.api.problems import PROBLEM_MEDIA_TYPE
from app.schemas.problems import (
    IdempotencyKeyMismatchProblem,
    InvalidReferenceProblem,
    Problem,
    ProblemBase,
    ValidationProblem,
)

JSON_MEDIA_TYPE = "application/json"
SCHEMA_REF_PREFIX = "#/components/schemas/"
# The keys of an OpenAPI path item that hold operations.
HTTP_METHODS = frozenset(
    {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
)


# The id in the example path of a 201 response's `Location` header.
EXAMPLE_ID = "0192f0c4-5b6e-7c3a-9d2f-1a2b3c4d5e6f"
VALIDATION_DESCRIPTION = (
    "The request isn't valid (`/problems/validation`); `errors` lists each problem"
)


def documented_problem(
    description: str, *models: type[ProblemBase[Any]]
) -> dict[str, Any]:
    """Describe an error response for a route's or router's ``responses``.

    FastAPI documents the problem schema under the route's own media type;
    ``document_problem_responses`` moves it to ``application/problem+json``.

    Args:
        description: What the error means for the operation, for clients,
            naming each named problem type it can be.
        *models: The schema of each problem type the response can be, such
            as ``ArchivedProblem``, listed in a ``oneOf`` with a discriminator
            on ``type`` when there are several. ``Problem`` if none are given,
            for an ``about:blank`` problem.

    Returns:
        The OpenAPI response, in the form FastAPI's ``responses`` takes.
    """
    model: Any = Problem
    if len(models) == 1:
        (model,) = models
    elif models:
        model = Annotated[reduce(operator.or_, models), Field(discriminator="type")]
    return {
        "model": model,
        "description": description,
        "content": {PROBLEM_MEDIA_TYPE: {}},
    }


UNPROCESSABLE_REFERENCES = documented_problem(
    "The request isn't valid (`/problems/validation`), or refers to records that"
    " don't exist or are archived (`/problems/invalid-reference`); `errors` lists"
    " each problem",
    ValidationProblem,
    InvalidReferenceProblem,
)
UNPROCESSABLE_CREATE = documented_problem(
    "The request isn't valid (`/problems/validation`), with `errors` listing each"
    " problem, or its `Idempotency-Key` was already used with a different request"
    " (`/problems/idempotency-key-mismatch`)",
    ValidationProblem,
    IdempotencyKeyMismatchProblem,
)
UNPROCESSABLE_CREATE_REFERENCES = documented_problem(
    "The request isn't valid (`/problems/validation`) or refers to records that"
    " don't exist or are archived (`/problems/invalid-reference`), with `errors`"
    " listing each problem, or its `Idempotency-Key` was already used with a"
    " different request (`/problems/idempotency-key-mismatch`)",
    ValidationProblem,
    InvalidReferenceProblem,
    IdempotencyKeyMismatchProblem,
)


def document_problem_responses(document: dict[str, Any]) -> dict[str, Any]:
    """Document every error response as ``application/problem+json``.

    Responses declared with ``documented_problem`` have their schema moved to
    the problem media type, without the title FastAPI gives a ``oneOf``.
    FastAPI's own validation error response is replaced by the validation
    problem, with its schemas added if no operation has defined them. An
    operation whose only input is its path loses that response instead, as a
    malformed path id returns 404.

    Args:
        document: The OpenAPI document FastAPI generated.

    Returns:
        The same document, changed in place.
    """
    validation_problem_schema = {
        "$ref": f"{SCHEMA_REF_PREFIX}{ValidationProblem.__name__}"
    }
    validation_schema = {"$ref": f"{SCHEMA_REF_PREFIX}HTTPValidationError"}
    schemas = document.setdefault("components", {}).setdefault("schemas", {})
    replaced_validation = False
    for path_item in document.get("paths", {}).values():
        for method, operation in path_item.items():
            if method not in HTTP_METHODS:
                continue
            responses = operation.get("responses", {})
            for status, response in list(responses.items()):
                content = response.get("content", {})
                if PROBLEM_MEDIA_TYPE in content:
                    if (media := content.pop(JSON_MEDIA_TYPE, None)) is not None:
                        if "oneOf" in media["schema"]:
                            media["schema"].pop("title", None)
                        content[PROBLEM_MEDIA_TYPE] = media
                elif content.get(JSON_MEDIA_TYPE, {}).get("schema") == (
                    validation_schema
                ):
                    if _has_only_path_input(operation):
                        del responses[status]
                    else:
                        response["description"] = VALIDATION_DESCRIPTION
                        response["content"] = {
                            PROBLEM_MEDIA_TYPE: {"schema": validation_problem_schema}
                        }
                        replaced_validation = True
    if replaced_validation:
        _add_problem_schemas(schemas)
    for unused in ("HTTPValidationError", "ValidationError"):
        schemas.pop(unused, None)
    return document


def _has_only_path_input(operation: dict[str, Any]) -> bool:
    """Tell whether an OpenAPI operation's only input is its path.

    Args:
        operation: The operation, as FastAPI generated it.

    Returns:
        True if every parameter is in the path and there is no request body.
    """
    parameters = operation.get("parameters", [])
    return "requestBody" not in operation and all(
        parameter["in"] == "path" for parameter in parameters
    )


def _add_problem_schemas(schemas: dict[str, Any]) -> None:
    """Add the validation problem's schemas to an OpenAPI document's, unless there.

    Args:
        schemas: The document's component schemas, changed in place.
    """
    name = ValidationProblem.__name__
    if name in schemas:
        return
    schema = ValidationProblem.model_json_schema(
        ref_template=f"{SCHEMA_REF_PREFIX}{{model}}", mode="serialization"
    )
    added = schema.pop("$defs", {}) | {name: schema}
    # Pydantic documents members that default to None with a null default;
    # the API leaves those members out, as FastAPI's own output says.
    for added_schema in added.values():
        for member in added_schema.get("properties", {}).values():
            if "default" in member and member["default"] is None:
                del member["default"]
    schemas.update(added)
