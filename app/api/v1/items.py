"""Item endpoints."""

from collections.abc import Sequence
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path, Query, Request, Response, status

from app.api.dependencies import (
    CurrentUserDep,
    IdempotentCreateDep,
    ItemCategoryRepositoryDep,
    ItemRepositoryDep,
    TagRepositoryDep,
)
from app.api.idempotency import NewRecord
from app.api.openapi import (
    EXAMPLE_ID,
    UNPROCESSABLE_CREATE_REFERENCES,
    UNPROCESSABLE_REFERENCES,
    documented_problem,
)
from app.api.problems import (
    INVALID_REFERENCE,
    INVALID_REFERENCE_DETAIL,
    NAME_CONFLICT,
    PARENT_ARCHIVED_ITEM_CATEGORY,
    ProblemError,
)
from app.api.routing import SingleValueRoute
from app.core.errors import InvalidReferenceError
from app.schemas.item_categories import ItemCategoryReference
from app.schemas.items import (
    ItemCreateRequest,
    ItemListRow,
    ItemNameConflictProblem,
    ItemPage,
    ItemParameters,
    ItemParentArchivedProblem,
    ItemReference,
    ItemResponse,
    ItemSizeList,
    ItemSizeParameters,
    ItemUpdateRequest,
)
from app.schemas.problems import (
    ArchivedProblem,
    InUseTransactionProblem,
    ProblemErrorEntry,
)
from app.services import items

router = APIRouter(prefix="/items", tags=["items"], route_class=SingleValueRoute)

# camelCase on the wire, as the rest of the API is.
ItemIdPath = Annotated[UUID, Path(alias="itemId", title="Item Id")]
ITEM_NOT_FOUND = documented_problem(
    "The current user has no item with this id, or the id is malformed"
)


@router.get(
    "",
    operation_id="listItems",
    summary="List items",
    description="Return one page of the current user's items, active ones by"
    " default, sorted by name, or with `sort=itemCategory` by item category"
    " name, then item name, with `order` applying to both names. Rows leave"
    " out the sizes, which `getItem` returns.",
    response_description="The page of items",
)
def list_items(
    parameters: Annotated[ItemParameters, Query()],
    item_repo: ItemRepositoryDep,
    user: CurrentUserDep,
) -> ItemPage:
    """Return one page of the current user's items.

    Args:
        parameters: Which items to list, and which page of them.
        item_repo: The repository to list the items from.
        user: The current user.

    Returns:
        The page of items.
    """
    page = items.list_items(item_repo, user.id, parameters.criteria())
    records = [ItemListRow.from_item(item) for item in page.records]
    return ItemPage.build(records, parameters, page.total_items)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    operation_id="createItem",
    summary="Create an item",
    description="Create an active item for the current user, in one of their"
    " active item categories, with the sizes and tags it lists.",
    responses={
        status.HTTP_201_CREATED: {
            "model": ItemResponse,
            "description": "The new item",
            "headers": {
                "Location": {
                    "description": "The new item's path.",
                    "schema": {"type": "string"},
                    "example": f"/api/v1/items/{EXAMPLE_ID}",
                }
            },
        },
        status.HTTP_409_CONFLICT: documented_problem(
            "The current user already has an item with this name, ignoring case,"
            " archived or not (`/problems/name-conflict`); `existing` names it and"
            " `itemCategory` its item category",
            ItemNameConflictProblem,
        ),
        status.HTTP_422_UNPROCESSABLE_CONTENT: UNPROCESSABLE_CREATE_REFERENCES,
    },
)
def create_item(
    body: ItemCreateRequest,
    request: Request,
    creation: IdempotentCreateDep,
    item_repo: ItemRepositoryDep,
    item_category_repo: ItemCategoryRepositoryDep,
    tag_repo: TagRepositoryDep,
    user: CurrentUserDep,
) -> Response:
    """Create an active item for the current user.

    Args:
        body: The item to create.
        request: The request, to build the new item's path.
        creation: The create request, replayed if it repeats an earlier one.
        item_repo: The repository to store the item in.
        item_category_repo: The repository to check the item category in.
        tag_repo: The repository to check the tags in.
        user: The current user.

    Returns:
        The 201 response holding the new item.

    Raises:
        ProblemError: An invalid reference, if the item category is unknown,
            another user's or archived, or a tag is unknown or another user's,
            or a name conflict, if the user already has an item with the name.
    """

    def create() -> NewRecord:
        try:
            created = items.create_item(
                item_repo,
                item_category_repo,
                tag_repo,
                user.id,
                body.name,
                body.item_category_id,
                [size.size() for size in body.sizes],
                body.tag_ids,
            )
        except InvalidReferenceError as error:
            raise _invalid_reference_problem(
                error, body.item_category_id, body.tag_ids
            ) from error
        except items.ItemNameConflictError as error:
            raise _name_conflict_problem(error) from error
        location = request.app.url_path_for("get_item", itemId=str(created.item.id))
        return NewRecord(ItemResponse.from_item(created), location)

    return creation.run(body, create)


@router.get(
    "/{itemId}",
    operation_id="getItem",
    summary="Get an item",
    description="Return one of the current user's items, archived or not.",
    response_description="The item",
    responses={status.HTTP_404_NOT_FOUND: ITEM_NOT_FOUND},
)
def get_item(
    item_id: ItemIdPath,
    item_repo: ItemRepositoryDep,
    item_category_repo: ItemCategoryRepositoryDep,
    user: CurrentUserDep,
) -> ItemResponse:
    """Return one of the current user's items, archived or not.

    Args:
        item_id: The id of the item to return.
        item_repo: The repository to look the item up in.
        item_category_repo: The repository to look its item category up in.
        user: The current user.

    Returns:
        The item.
    """
    item = items.get_item(item_repo, item_category_repo, user.id, item_id)
    return ItemResponse.from_item(item)


@router.put(
    "/{itemId}",
    operation_id="updateItem",
    summary="Update an item",
    description="Update the entire item, one of the current user's active ones,"
    " including its sizes and tags. Archive or unarchive an item with its own"
    " endpoints.",
    response_description="The updated item",
    responses={
        status.HTTP_404_NOT_FOUND: ITEM_NOT_FOUND,
        status.HTTP_409_CONFLICT: documented_problem(
            "The item is archived (`/problems/archived`), or the current user"
            " already has another item with this name, ignoring case, archived or"
            " not (`/problems/name-conflict`, with `existing` naming it and"
            " `itemCategory` its item category)",
            ArchivedProblem,
            ItemNameConflictProblem,
        ),
        status.HTTP_422_UNPROCESSABLE_CONTENT: UNPROCESSABLE_REFERENCES,
    },
)
def update_item(
    item_id: ItemIdPath,
    body: ItemUpdateRequest,
    item_repo: ItemRepositoryDep,
    item_category_repo: ItemCategoryRepositoryDep,
    tag_repo: TagRepositoryDep,
    user: CurrentUserDep,
) -> ItemResponse:
    """Update the entire item, one of the current user's active ones.

    Args:
        item_id: The id of the item to update.
        body: The item's new values.
        item_repo: The repository the item is stored in.
        item_category_repo: The repository to check the item category in.
        tag_repo: The repository to check the tags in.
        user: The current user.

    Returns:
        The updated item.

    Raises:
        ProblemError: An invalid reference, if the item category is unknown,
            another user's or archived, or a tag is unknown or another user's,
            or a name conflict, if the user already has another item with the
            name.
    """
    try:
        item = items.update_item(
            item_repo,
            item_category_repo,
            tag_repo,
            user.id,
            item_id,
            body.name,
            body.item_category_id,
            [size.size() for size in body.sizes],
            body.tag_ids,
        )
    except InvalidReferenceError as error:
        raise _invalid_reference_problem(
            error, body.item_category_id, body.tag_ids
        ) from error
    except items.ItemNameConflictError as error:
        raise _name_conflict_problem(error) from error
    return ItemResponse.from_item(item)


@router.delete(
    "/{itemId}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteItem",
    summary="Delete an item",
    description="Delete one of the current user's items, archived or not, with its"
    " sizes and tags. An item that a transaction uses, through any of its sizes,"
    " archived ones included, can't be deleted; archive it instead.",
    response_description="The item was deleted",
    responses={
        status.HTTP_404_NOT_FOUND: ITEM_NOT_FOUND,
        status.HTTP_409_CONFLICT: documented_problem(
            "A transaction uses one of the item's sizes"
            " (`/problems/in-use/transaction`), so it can't be deleted; archive it"
            " instead",
            InUseTransactionProblem,
        ),
    },
)
def delete_item(
    item_id: ItemIdPath, item_repo: ItemRepositoryDep, user: CurrentUserDep
) -> None:
    """Delete one of the current user's items, archived or not, with its sizes and tags.

    Args:
        item_id: The id of the item to delete.
        item_repo: The repository the item is stored in.
        user: The current user.
    """
    items.delete_item(item_repo, user.id, item_id)


@router.post(
    "/{itemId}/archive",
    operation_id="archiveItem",
    summary="Archive an item",
    description="Archive one of the current user's items, which hides it from"
    " lists by default. Its active sizes are archived with it, with the same"
    " `archivedAt`. Archiving an archived item changes nothing and archives none"
    " of its sizes, so its `archivedAt` keeps its first value and the request is"
    " safe to repeat.",
    response_description="The archived item",
    responses={status.HTTP_404_NOT_FOUND: ITEM_NOT_FOUND},
)
def archive_item(
    item_id: ItemIdPath,
    item_repo: ItemRepositoryDep,
    item_category_repo: ItemCategoryRepositoryDep,
    user: CurrentUserDep,
) -> ItemResponse:
    """Archive one of the current user's items, with its active sizes.

    Args:
        item_id: The id of the item to archive.
        item_repo: The repository the item is stored in.
        item_category_repo: The repository to look its item category up in.
        user: The current user.

    Returns:
        The archived item.
    """
    item = items.archive_item(item_repo, item_category_repo, user.id, item_id)
    return ItemResponse.from_item(item)


@router.post(
    "/{itemId}/unarchive",
    operation_id="unarchiveItem",
    summary="Unarchive an item",
    description="Unarchive one of the current user's items, along with the sizes"
    " archived with it. Sizes archived on their own stay archived. An item can't"
    " be unarchived while its item category is archived; unarchive the item"
    " category instead, which unarchives the items archived with it. Unarchiving"
    " an active item changes nothing, so the request is safe to repeat.",
    response_description="The active item",
    responses={
        status.HTTP_404_NOT_FOUND: ITEM_NOT_FOUND,
        status.HTTP_409_CONFLICT: documented_problem(
            "The item's item category is archived"
            " (`/problems/parent-archived/item-category`), so the item can't be"
            " unarchived; `itemCategory` names it",
            ItemParentArchivedProblem,
        ),
    },
)
def unarchive_item(
    item_id: ItemIdPath,
    item_repo: ItemRepositoryDep,
    item_category_repo: ItemCategoryRepositoryDep,
    user: CurrentUserDep,
) -> ItemResponse:
    """Unarchive one of the current user's items, restoring its sizes.

    Args:
        item_id: The id of the item to unarchive.
        item_repo: The repository the item is stored in.
        item_category_repo: The repository to look its item category up in.
        user: The current user.

    Returns:
        The active item.

    Raises:
        ProblemError: A parent archived problem, if the item's item category is
            archived.
    """
    try:
        item = items.unarchive_item(item_repo, item_category_repo, user.id, item_id)
    except items.ItemParentArchivedError as error:
        raise ProblemError(
            PARENT_ARCHIVED_ITEM_CATEGORY,
            f"The item category '{error.item_category.name}' is archived;"
            " unarchive it before the item.",
            item_category=ItemCategoryReference.from_reference(error.item_category),
        ) from error
    return ItemResponse.from_item(item)


@router.get(
    "/{itemId}/sizes",
    operation_id="listItemSizes",
    summary="List item sizes",
    description="Return the sizes of one of the current user's items, whether the"
    " item is archived or not, listing only its active sizes by default. An"
    " archived item has only archived sizes, so list them with `archived` set to"
    " `true` or `all`. The list isn't paged.",
    response_description="The item's sizes",
    responses={status.HTTP_404_NOT_FOUND: ITEM_NOT_FOUND},
)
def list_item_sizes(
    item_id: ItemIdPath,
    parameters: Annotated[ItemSizeParameters, Query()],
    item_repo: ItemRepositoryDep,
    user: CurrentUserDep,
) -> ItemSizeList:
    """Return the sizes of one of the current user's items, archived or not.

    Args:
        item_id: The id of the item whose sizes to return.
        parameters: Which of the item's sizes to list.
        item_repo: The repository the item and its sizes are stored in.
        user: The current user.

    Returns:
        The item's sizes.
    """
    sizes = items.list_item_sizes(item_repo, user.id, item_id, parameters.archived)
    return ItemSizeList.from_item_sizes(sizes)


def _invalid_reference_problem(
    error: InvalidReferenceError, item_category_id: UUID, tag_ids: Sequence[UUID]
) -> ProblemError:
    """Build the invalid reference problem for a body's item category and tags.

    Args:
        error: The refusal, naming the ids that can't be used.
        item_category_id: The body's ``itemCategoryId``.
        tag_ids: The body's ``tagIds``.

    Returns:
        The problem, with an ``errors`` entry pointing at each invalid id.
    """
    category_errors = (
        [
            ProblemErrorEntry(
                detail="There is no active item category with this id.",
                pointer="/itemCategoryId",
            )
        ]
        if item_category_id in error.ids
        else []
    )
    tag_errors = [
        ProblemErrorEntry(
            detail="There is no tag with this id.", pointer=f"/tagIds/{index}"
        )
        for index, tag_id in enumerate(tag_ids)
        if tag_id in error.ids
    ]
    return ProblemError(
        INVALID_REFERENCE,
        INVALID_REFERENCE_DETAIL,
        errors=category_errors + tag_errors,
    )


def _name_conflict_problem(error: items.ItemNameConflictError) -> ProblemError:
    """Build the name conflict problem for an item's name.

    Args:
        error: The conflict, naming the item that already has the name and its
            item category.

    Returns:
        The problem, with ``existing`` naming that item and ``itemCategory`` its
        item category.
    """
    return ProblemError(
        NAME_CONFLICT,
        f"An item named '{error.existing.name}' already exists.",
        existing=ItemReference.from_item(error.existing),
        item_category=ItemCategoryReference.from_reference(error.item_category),
    )
