"""Tag endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path, Query, Request, Response, status

from app.api.dependencies import (
    CurrentUserDep,
    IdempotentCreateDep,
    TagRepositoryDep,
)
from app.api.idempotency import NewRecord
from app.api.openapi import EXAMPLE_ID, UNPROCESSABLE_CREATE, documented_problem
from app.api.problems import NAME_CONFLICT, ProblemError
from app.api.routing import SingleValueRoute
from app.schemas.pagination import LookupResourceParameters
from app.schemas.tags import (
    TagNameConflictProblem,
    TagPage,
    TagReference,
    TagRequest,
    TagResponse,
)
from app.services import tags

router = APIRouter(prefix="/tags", tags=["tags"], route_class=SingleValueRoute)

# camelCase on the wire, as the rest of the API is.
TagIdPath = Annotated[UUID, Path(alias="tagId", title="Tag Id")]
TAG_NOT_FOUND = documented_problem(
    "The current user has no tag with this id, or the id is malformed"
)


@router.get(
    "",
    operation_id="listTags",
    summary="List tags",
    description="Return one page of the current user's tags, sorted by name.",
    response_description="The page of tags",
)
def list_tags(
    parameters: Annotated[LookupResourceParameters, Query()],
    tag_repo: TagRepositoryDep,
    user: CurrentUserDep,
) -> TagPage:
    """Return one page of the current user's tags.

    Args:
        parameters: Which tags to list, and which page of them.
        tag_repo: The repository to list the tags from.
        user: The current user.

    Returns:
        The page of tags.
    """
    page = tags.list_tags(tag_repo, user.id, parameters.criteria())
    records = [TagResponse.from_tag(tag) for tag in page.records]
    return TagPage.build(records, parameters, page.total_items)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    operation_id="createTag",
    summary="Create a tag",
    description="Create a tag for the current user.",
    responses={
        status.HTTP_201_CREATED: {
            "model": TagResponse,
            "description": "The new tag",
            "headers": {
                "Location": {
                    "description": "The new tag's path.",
                    "schema": {"type": "string"},
                    "example": f"/api/v1/tags/{EXAMPLE_ID}",
                }
            },
        },
        status.HTTP_409_CONFLICT: documented_problem(
            "The current user already has a tag with this name, ignoring case"
            " (`/problems/name-conflict`); `existing` names it",
            TagNameConflictProblem,
        ),
        status.HTTP_422_UNPROCESSABLE_CONTENT: UNPROCESSABLE_CREATE,
    },
)
def create_tag(
    body: TagRequest,
    request: Request,
    creation: IdempotentCreateDep,
    tag_repo: TagRepositoryDep,
    user: CurrentUserDep,
) -> Response:
    """Create a tag for the current user.

    Args:
        body: The tag to create.
        request: The request, to build the new tag's path.
        creation: The create request, replayed if it repeats an earlier one.
        tag_repo: The repository to store the tag in.
        user: The current user.

    Returns:
        The 201 response holding the new tag.

    Raises:
        ProblemError: A name conflict, if the user already has a tag with the
            name.
    """

    def create() -> NewRecord:
        try:
            tag = tags.create_tag(tag_repo, user.id, body.name)
        except tags.TagNameConflictError as error:
            raise _name_conflict_problem(error) from error
        location = request.app.url_path_for("get_tag", tagId=str(tag.id))
        return NewRecord(TagResponse.from_tag(tag), location)

    return creation.run(body, create)


@router.get(
    "/{tagId}",
    operation_id="getTag",
    summary="Get a tag",
    description="Return one of the current user's tags.",
    response_description="The tag",
    responses={status.HTTP_404_NOT_FOUND: TAG_NOT_FOUND},
)
def get_tag(
    tag_id: TagIdPath, tag_repo: TagRepositoryDep, user: CurrentUserDep
) -> TagResponse:
    """Return one of the current user's tags.

    Args:
        tag_id: The id of the tag to return.
        tag_repo: The repository to look the tag up in.
        user: The current user.

    Returns:
        The tag.
    """
    return TagResponse.from_tag(tags.get_tag(tag_repo, user.id, tag_id))


@router.put(
    "/{tagId}",
    operation_id="updateTag",
    summary="Update a tag",
    description="Update the entire tag, one of the current user's tags.",
    response_description="The updated tag",
    responses={
        status.HTTP_404_NOT_FOUND: TAG_NOT_FOUND,
        status.HTTP_409_CONFLICT: documented_problem(
            "The current user already has another tag with this name, ignoring"
            " case (`/problems/name-conflict`); `existing` names it",
            TagNameConflictProblem,
        ),
    },
)
def update_tag(
    tag_id: TagIdPath,
    body: TagRequest,
    tag_repo: TagRepositoryDep,
    user: CurrentUserDep,
) -> TagResponse:
    """Update the entire tag, one of the current user's tags.

    Args:
        tag_id: The id of the tag to update.
        body: The tag's new values.
        tag_repo: The repository the tag is stored in.
        user: The current user.

    Returns:
        The updated tag.

    Raises:
        ProblemError: A name conflict, if the user already has another tag
            with the name.
    """
    try:
        tag = tags.update_tag(tag_repo, user.id, tag_id, body.name)
    except tags.TagNameConflictError as error:
        raise _name_conflict_problem(error) from error
    return TagResponse.from_tag(tag)


@router.delete(
    "/{tagId}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteTag",
    summary="Delete a tag",
    description="Delete one of the current user's tags, which removes it from"
    " the items it's on.",
    response_description="The tag was deleted",
    responses={status.HTTP_404_NOT_FOUND: TAG_NOT_FOUND},
)
def delete_tag(
    tag_id: TagIdPath, tag_repo: TagRepositoryDep, user: CurrentUserDep
) -> None:
    """Delete one of the current user's tags, removing it from its items.

    Args:
        tag_id: The id of the tag to delete.
        tag_repo: The repository the tag is stored in.
        user: The current user.
    """
    tags.delete_tag(tag_repo, user.id, tag_id)


def _name_conflict_problem(error: tags.TagNameConflictError) -> ProblemError:
    """Build the name conflict problem for a tag's name.

    Args:
        error: The conflict, naming the tag that already has the name.

    Returns:
        The problem, with ``existing`` naming that tag.
    """
    return ProblemError(
        NAME_CONFLICT,
        f"A tag named '{error.existing.name}' already exists.",
        existing=TagReference.from_tag(error.existing),
    )
