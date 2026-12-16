"""Item category endpoints."""

from collections.abc import Sequence
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path, Query, Request, Response, status

from app.api.dependencies import (
    CurrentUserDep,
    IdempotentCreateDep,
    ItemCategoryRepositoryDep,
    ItemRepositoryDep,
    TransactionCategoryRepositoryDep,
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
    ProblemError,
)
from app.api.routing import SingleValueRoute
from app.core.errors import InvalidReferenceError
from app.schemas.item_categories import (
    ItemCategoryCreateRequest,
    ItemCategoryListRow,
    ItemCategoryNameConflictProblem,
    ItemCategoryPage,
    ItemCategoryParameters,
    ItemCategoryReference,
    ItemCategoryResponse,
    ItemCategoryUpdateRequest,
)
from app.schemas.problems import ArchivedProblem, InUseItemProblem, ProblemErrorEntry
from app.services import item_categories

router = APIRouter(
    prefix="/item-categories",
    tags=["item-categories"],
    route_class=SingleValueRoute,
)

# camelCase on the wire, as the rest of the API is.
ItemCategoryIdPath = Annotated[
    UUID, Path(alias="itemCategoryId", title="Item Category Id")
]
ITEM_CATEGORY_NOT_FOUND = documented_problem(
    "The current user has no item category with this id, or the id is malformed"
)


@router.get(
    "",
    operation_id="listItemCategories",
    summary="List item categories",
    description="Return one page of the current user's item categories, active"
    " ones by default, sorted by name. Rows leave out the linked transaction"
    " categories, which `getItemCategory` returns.",
    response_description="The page of item categories",
)
def list_item_categories(
    parameters: Annotated[ItemCategoryParameters, Query()],
    item_category_repo: ItemCategoryRepositoryDep,
    user: CurrentUserDep,
) -> ItemCategoryPage:
    """Return one page of the current user's item categories.

    Args:
        parameters: Which categories to list, and which page of them.
        item_category_repo: The repository to list the categories from.
        user: The current user.

    Returns:
        The page of item categories.
    """
    page = item_categories.list_item_categories(
        item_category_repo, user.id, parameters.criteria()
    )
    records = [
        ItemCategoryListRow.from_item_category(category) for category in page.records
    ]
    return ItemCategoryPage.build(records, parameters, page.total_items)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    operation_id="createItemCategory",
    summary="Create an item category",
    description="Create an active item category for the current user, linked to"
    " the transaction categories it lists.",
    responses={
        status.HTTP_201_CREATED: {
            "model": ItemCategoryResponse,
            "description": "The new item category",
            "headers": {
                "Location": {
                    "description": "The new item category's path.",
                    "schema": {"type": "string"},
                    "example": f"/api/v1/item-categories/{EXAMPLE_ID}",
                }
            },
        },
        status.HTTP_409_CONFLICT: documented_problem(
            "The current user already has an item category with this name,"
            " ignoring case, archived or not (`/problems/name-conflict`);"
            " `existing` names it",
            ItemCategoryNameConflictProblem,
        ),
        status.HTTP_422_UNPROCESSABLE_CONTENT: UNPROCESSABLE_CREATE_REFERENCES,
    },
)
def create_item_category(
    body: ItemCategoryCreateRequest,
    request: Request,
    creation: IdempotentCreateDep,
    item_category_repo: ItemCategoryRepositoryDep,
    transaction_category_repo: TransactionCategoryRepositoryDep,
    user: CurrentUserDep,
) -> Response:
    """Create an active item category for the current user.

    Args:
        body: The item category to create.
        request: The request, to build the new category's path.
        creation: The create request, replayed if it repeats an earlier one.
        item_category_repo: The repository to store the category in.
        transaction_category_repo: The repository to check the transaction
            categories in.
        user: The current user.

    Returns:
        The 201 response holding the new category.

    Raises:
        ProblemError: An invalid reference, if a transaction category is
            unknown, another user's or archived, or a name conflict, if the
            user already has an item category with the name.
    """

    def create() -> NewRecord:
        try:
            created = item_categories.create_item_category(
                item_category_repo,
                transaction_category_repo,
                user.id,
                body.name,
                body.transaction_category_ids,
            )
        except InvalidReferenceError as error:
            raise _invalid_reference_problem(
                error, body.transaction_category_ids
            ) from error
        except item_categories.ItemCategoryNameConflictError as error:
            raise _name_conflict_problem(error) from error
        location = request.app.url_path_for(
            "get_item_category", itemCategoryId=str(created.category.id)
        )
        return NewRecord(ItemCategoryResponse.from_item_category(created), location)

    return creation.run(body, create)


@router.get(
    "/{itemCategoryId}",
    operation_id="getItemCategory",
    summary="Get an item category",
    description="Return one of the current user's item categories, archived or not.",
    response_description="The item category",
    responses={status.HTTP_404_NOT_FOUND: ITEM_CATEGORY_NOT_FOUND},
)
def get_item_category(
    category_id: ItemCategoryIdPath,
    item_category_repo: ItemCategoryRepositoryDep,
    user: CurrentUserDep,
) -> ItemCategoryResponse:
    """Return one of the current user's item categories, archived or not.

    Args:
        category_id: The id of the item category to return.
        item_category_repo: The repository to look the category up in.
        user: The current user.

    Returns:
        The item category.
    """
    category = item_categories.get_item_category(
        item_category_repo, user.id, category_id
    )
    return ItemCategoryResponse.from_item_category(category)


@router.put(
    "/{itemCategoryId}",
    operation_id="updateItemCategory",
    summary="Update an item category",
    description="Update the entire item category, one of the current user's"
    " active ones, including its links to active transaction categories. Archive"
    " or unarchive an item category with its own endpoints.",
    response_description="The updated item category",
    responses={
        status.HTTP_404_NOT_FOUND: ITEM_CATEGORY_NOT_FOUND,
        status.HTTP_409_CONFLICT: documented_problem(
            "The item category is archived (`/problems/archived`), or the current"
            " user already has another item category with this name, ignoring"
            " case, archived or not (`/problems/name-conflict`, with `existing`"
            " naming it)",
            ArchivedProblem,
            ItemCategoryNameConflictProblem,
        ),
        status.HTTP_422_UNPROCESSABLE_CONTENT: UNPROCESSABLE_REFERENCES,
    },
)
def update_item_category(
    category_id: ItemCategoryIdPath,
    body: ItemCategoryUpdateRequest,
    item_category_repo: ItemCategoryRepositoryDep,
    transaction_category_repo: TransactionCategoryRepositoryDep,
    user: CurrentUserDep,
) -> ItemCategoryResponse:
    """Update the entire item category, one of the current user's active ones.

    Args:
        category_id: The id of the item category to update.
        body: The item category's new values.
        item_category_repo: The repository the category is stored in.
        transaction_category_repo: The repository to check the transaction
            categories in.
        user: The current user.

    Returns:
        The updated item category.

    Raises:
        ProblemError: An invalid reference, if a transaction category is
            unknown, another user's or archived, or a name conflict, if the
            user already has another item category with the name.
    """
    try:
        category = item_categories.update_item_category(
            item_category_repo,
            transaction_category_repo,
            user.id,
            category_id,
            body.name,
            body.transaction_category_ids,
        )
    except InvalidReferenceError as error:
        raise _invalid_reference_problem(
            error, body.transaction_category_ids
        ) from error
    except item_categories.ItemCategoryNameConflictError as error:
        raise _name_conflict_problem(error) from error
    return ItemCategoryResponse.from_item_category(category)


@router.delete(
    "/{itemCategoryId}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteItemCategory",
    summary="Delete an item category",
    description="Delete one of the current user's item categories, archived or"
    " not, along with its links to transaction categories. An item category that"
    " an item uses, archived or not, can't be deleted; archive it instead.",
    response_description="The item category was deleted",
    responses={
        status.HTTP_404_NOT_FOUND: ITEM_CATEGORY_NOT_FOUND,
        status.HTTP_409_CONFLICT: documented_problem(
            "An item uses the item category, archived or not"
            " (`/problems/in-use/item`), so it can't be deleted; archive it"
            " instead. `GET /items?itemCategoryId=` with `archived=all` lists the"
            " items that use it",
            InUseItemProblem,
        ),
    },
)
def delete_item_category(
    category_id: ItemCategoryIdPath,
    item_category_repo: ItemCategoryRepositoryDep,
    user: CurrentUserDep,
) -> None:
    """Delete one of the current user's item categories, archived or not.

    Args:
        category_id: The id of the item category to delete.
        item_category_repo: The repository the category is stored in.
        user: The current user.
    """
    item_categories.delete_item_category(item_category_repo, user.id, category_id)


@router.post(
    "/{itemCategoryId}/archive",
    operation_id="archiveItemCategory",
    summary="Archive an item category",
    description="Archive one of the current user's item categories, which hides"
    " it from lists by default. Its active items and their active sizes are"
    " archived with it, with the same `archivedAt`. Its links to transaction"
    " categories are left as they are. Archiving an archived item category"
    " changes nothing and archives none of its items, so its `archivedAt` keeps"
    " its first value and the request is safe to repeat.",
    response_description="The archived item category",
    responses={status.HTTP_404_NOT_FOUND: ITEM_CATEGORY_NOT_FOUND},
)
def archive_item_category(
    category_id: ItemCategoryIdPath,
    item_category_repo: ItemCategoryRepositoryDep,
    item_repo: ItemRepositoryDep,
    user: CurrentUserDep,
) -> ItemCategoryResponse:
    """Archive one of the current user's item categories, with its active items.

    Args:
        category_id: The id of the item category to archive.
        item_category_repo: The repository the category is stored in.
        item_repo: The repository the category's items are stored in.
        user: The current user.

    Returns:
        The archived item category.
    """
    category = item_categories.archive_item_category(
        item_category_repo, item_repo, user.id, category_id
    )
    return ItemCategoryResponse.from_item_category(category)


@router.post(
    "/{itemCategoryId}/unarchive",
    operation_id="unarchiveItemCategory",
    summary="Unarchive an item category",
    description="Unarchive one of the current user's item categories, along with"
    " the items and sizes archived with it. Items and sizes archived on their own"
    " stay archived. An item category whose transaction categories are all"
    " archived can be unarchived, and lists none until one is unarchived or an"
    " update links another. Unarchiving an active item category changes nothing,"
    " so the request is safe to repeat.",
    response_description="The active item category",
    responses={status.HTTP_404_NOT_FOUND: ITEM_CATEGORY_NOT_FOUND},
)
def unarchive_item_category(
    category_id: ItemCategoryIdPath,
    item_category_repo: ItemCategoryRepositoryDep,
    item_repo: ItemRepositoryDep,
    user: CurrentUserDep,
) -> ItemCategoryResponse:
    """Unarchive one of the current user's item categories, restoring its items.

    Args:
        category_id: The id of the item category to unarchive.
        item_category_repo: The repository the category is stored in.
        item_repo: The repository the category's items are stored in.
        user: The current user.

    Returns:
        The active item category.
    """
    category = item_categories.unarchive_item_category(
        item_category_repo, item_repo, user.id, category_id
    )
    return ItemCategoryResponse.from_item_category(category)


def _invalid_reference_problem(
    error: InvalidReferenceError, transaction_category_ids: Sequence[UUID]
) -> ProblemError:
    """Build the invalid reference problem for a body's transaction categories.

    Args:
        error: The refusal, naming the ids that can't be used.
        transaction_category_ids: The body's ``transactionCategoryIds``.

    Returns:
        The problem, with an ``errors`` entry pointing at each invalid id.
    """
    errors = [
        ProblemErrorEntry(
            detail="There is no active transaction category with this id.",
            pointer=f"/transactionCategoryIds/{index}",
        )
        for index, category_id in enumerate(transaction_category_ids)
        if category_id in error.ids
    ]
    return ProblemError(INVALID_REFERENCE, INVALID_REFERENCE_DETAIL, errors=errors)


def _name_conflict_problem(
    error: item_categories.ItemCategoryNameConflictError,
) -> ProblemError:
    """Build the name conflict problem for an item category's name.

    Args:
        error: The conflict, naming the category that already has the name.

    Returns:
        The problem, with ``existing`` naming that category.
    """
    return ProblemError(
        NAME_CONFLICT,
        f"An item category named '{error.existing.name}' already exists.",
        existing=ItemCategoryReference.from_item_category(error.existing),
    )
