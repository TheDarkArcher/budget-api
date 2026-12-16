"""Transaction category endpoints."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path, Query, Request, Response, status

from app.api.dependencies import (
    CurrentUserDep,
    IdempotentCreateDep,
    TransactionCategoryRepositoryDep,
)
from app.api.idempotency import NewRecord
from app.api.openapi import EXAMPLE_ID, UNPROCESSABLE_CREATE, documented_problem
from app.api.problems import NAME_CONFLICT, ProblemError
from app.api.routing import SingleValueRoute
from app.schemas.problems import (
    ArchivedProblem,
    InUseItemCategoryProblem,
    InUseTransactionProblem,
)
from app.schemas.transaction_categories import (
    TransactionCategoryCreateRequest,
    TransactionCategoryNameConflictProblem,
    TransactionCategoryPage,
    TransactionCategoryParameters,
    TransactionCategoryReference,
    TransactionCategoryResponse,
    TransactionCategoryUpdateRequest,
)
from app.services import transaction_categories

router = APIRouter(
    prefix="/transaction-categories",
    tags=["transaction-categories"],
    route_class=SingleValueRoute,
)

# camelCase on the wire, as the rest of the API is.
TransactionCategoryIdPath = Annotated[
    UUID, Path(alias="transactionCategoryId", title="Transaction Category Id")
]
TRANSACTION_CATEGORY_NOT_FOUND = documented_problem(
    "The current user has no transaction category with this id, or the id is malformed"
)


@router.get(
    "",
    operation_id="listTransactionCategories",
    summary="List transaction categories",
    description="Return one page of the current user's transaction categories,"
    " active ones of both types by default, sorted by name.",
    response_description="The page of transaction categories",
)
def list_transaction_categories(
    parameters: Annotated[TransactionCategoryParameters, Query()],
    transaction_category_repo: TransactionCategoryRepositoryDep,
    user: CurrentUserDep,
) -> TransactionCategoryPage:
    """Return one page of the current user's transaction categories.

    Args:
        parameters: Which categories to list, and which page of them.
        transaction_category_repo: The repository to list the categories from.
        user: The current user.

    Returns:
        The page of transaction categories.
    """
    page = transaction_categories.list_transaction_categories(
        transaction_category_repo, user.id, parameters.criteria()
    )
    records = [
        TransactionCategoryResponse.from_transaction_category(category)
        for category in page.records
    ]
    return TransactionCategoryPage.build(records, parameters, page.total_items)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    operation_id="createTransactionCategory",
    summary="Create a transaction category",
    description="Create an active transaction category for the current user."
    " Its `type` can't be changed later.",
    responses={
        status.HTTP_201_CREATED: {
            "model": TransactionCategoryResponse,
            "description": "The new transaction category",
            "headers": {
                "Location": {
                    "description": "The new transaction category's path.",
                    "schema": {"type": "string"},
                    "example": f"/api/v1/transaction-categories/{EXAMPLE_ID}",
                }
            },
        },
        status.HTTP_409_CONFLICT: documented_problem(
            "The current user already has a transaction category with this name,"
            " ignoring case, archived or not (`/problems/name-conflict`);"
            " `existing` names it",
            TransactionCategoryNameConflictProblem,
        ),
        status.HTTP_422_UNPROCESSABLE_CONTENT: UNPROCESSABLE_CREATE,
    },
)
def create_transaction_category(
    body: TransactionCategoryCreateRequest,
    request: Request,
    creation: IdempotentCreateDep,
    transaction_category_repo: TransactionCategoryRepositoryDep,
    user: CurrentUserDep,
) -> Response:
    """Create an active transaction category for the current user.

    Args:
        body: The transaction category to create.
        request: The request, to build the new category's path.
        creation: The create request, replayed if it repeats an earlier one.
        transaction_category_repo: The repository to store the category in.
        user: The current user.

    Returns:
        The 201 response holding the new category.

    Raises:
        ProblemError: A name conflict, if the user already has a transaction
            category with the name.
    """

    def create() -> NewRecord:
        try:
            category = transaction_categories.create_transaction_category(
                transaction_category_repo, user.id, body.name, body.type
            )
        except transaction_categories.TransactionCategoryNameConflictError as error:
            raise _name_conflict_problem(error) from error
        location = request.app.url_path_for(
            "get_transaction_category", transactionCategoryId=str(category.id)
        )
        response = TransactionCategoryResponse.from_transaction_category(category)
        return NewRecord(response, location)

    return creation.run(body, create)


@router.get(
    "/{transactionCategoryId}",
    operation_id="getTransactionCategory",
    summary="Get a transaction category",
    description="Return one of the current user's transaction categories,"
    " archived or not.",
    response_description="The transaction category",
    responses={status.HTTP_404_NOT_FOUND: TRANSACTION_CATEGORY_NOT_FOUND},
)
def get_transaction_category(
    category_id: TransactionCategoryIdPath,
    transaction_category_repo: TransactionCategoryRepositoryDep,
    user: CurrentUserDep,
) -> TransactionCategoryResponse:
    """Return one of the current user's transaction categories, archived or not.

    Args:
        category_id: The id of the transaction category to return.
        transaction_category_repo: The repository to look the category up in.
        user: The current user.

    Returns:
        The transaction category.
    """
    category = transaction_categories.get_transaction_category(
        transaction_category_repo, user.id, category_id
    )
    return TransactionCategoryResponse.from_transaction_category(category)


@router.put(
    "/{transactionCategoryId}",
    operation_id="updateTransactionCategory",
    summary="Update a transaction category",
    description="Update the entire transaction category, one of the current"
    " user's active ones. Its `type` can't be changed, so the body doesn't take"
    " it. Archive or unarchive a category with its own endpoints.",
    response_description="The updated transaction category",
    responses={
        status.HTTP_404_NOT_FOUND: TRANSACTION_CATEGORY_NOT_FOUND,
        status.HTTP_409_CONFLICT: documented_problem(
            "The transaction category is archived (`/problems/archived`), or the"
            " current user already has another transaction category with this"
            " name, ignoring case, archived or not (`/problems/name-conflict`,"
            " with `existing` naming it)",
            ArchivedProblem,
            TransactionCategoryNameConflictProblem,
        ),
    },
)
def update_transaction_category(
    category_id: TransactionCategoryIdPath,
    body: TransactionCategoryUpdateRequest,
    transaction_category_repo: TransactionCategoryRepositoryDep,
    user: CurrentUserDep,
) -> TransactionCategoryResponse:
    """Update the entire transaction category, one of the current user's active ones.

    Args:
        category_id: The id of the transaction category to update.
        body: The category's new values.
        transaction_category_repo: The repository the category is stored in.
        user: The current user.

    Returns:
        The updated transaction category.

    Raises:
        ProblemError: A name conflict, if the user already has another
            transaction category with the name.
    """
    try:
        category = transaction_categories.update_transaction_category(
            transaction_category_repo, user.id, category_id, body.name
        )
    except transaction_categories.TransactionCategoryNameConflictError as error:
        raise _name_conflict_problem(error) from error
    return TransactionCategoryResponse.from_transaction_category(category)


@router.delete(
    "/{transactionCategoryId}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="deleteTransactionCategory",
    summary="Delete a transaction category",
    description="Delete one of the current user's transaction categories,"
    " archived or not, along with its links to item categories. A category that"
    " a transaction uses can't be deleted; archive it instead. An active category"
    " linked to an active item category can't be deleted either; unlink it from"
    " its item categories first.",
    response_description="The transaction category was deleted",
    responses={
        status.HTTP_404_NOT_FOUND: TRANSACTION_CATEGORY_NOT_FOUND,
        status.HTTP_409_CONFLICT: documented_problem(
            "A transaction uses the category (`/problems/in-use/transaction`), so"
            " it can't be deleted; archive it instead. Otherwise, the category is"
            " active and linked to an active item category"
            " (`/problems/in-use/item-category`); find those item categories among"
            " the ones `GET /item-categories?transactionCategoryId=` returns. A"
            " category blocked for both reasons reports the transaction.",
            InUseTransactionProblem,
            InUseItemCategoryProblem,
        ),
    },
)
def delete_transaction_category(
    category_id: TransactionCategoryIdPath,
    transaction_category_repo: TransactionCategoryRepositoryDep,
    user: CurrentUserDep,
) -> None:
    """Delete one of the current user's transaction categories, archived or not.

    Args:
        category_id: The id of the transaction category to delete.
        transaction_category_repo: The repository the category is stored in.
        user: The current user.
    """
    transaction_categories.delete_transaction_category(
        transaction_category_repo, user.id, category_id
    )


@router.post(
    "/{transactionCategoryId}/archive",
    operation_id="archiveTransactionCategory",
    summary="Archive a transaction category",
    description="Archive one of the current user's transaction categories, which"
    " hides it from lists by default. Its links to item categories stay in place,"
    " and apply again once both categories are active. Archiving an archived"
    " category changes nothing, so its `archivedAt` keeps its first value and the"
    " request is safe to repeat.",
    response_description="The archived transaction category",
    responses={status.HTTP_404_NOT_FOUND: TRANSACTION_CATEGORY_NOT_FOUND},
)
def archive_transaction_category(
    category_id: TransactionCategoryIdPath,
    transaction_category_repo: TransactionCategoryRepositoryDep,
    user: CurrentUserDep,
) -> TransactionCategoryResponse:
    """Archive one of the current user's transaction categories.

    An archived category is left unchanged.

    Args:
        category_id: The id of the transaction category to archive.
        transaction_category_repo: The repository the category is stored in.
        user: The current user.

    Returns:
        The archived transaction category.
    """
    category = transaction_categories.archive_transaction_category(
        transaction_category_repo, user.id, category_id
    )
    return TransactionCategoryResponse.from_transaction_category(category)


@router.post(
    "/{transactionCategoryId}/unarchive",
    operation_id="unarchiveTransactionCategory",
    summary="Unarchive a transaction category",
    description="Unarchive one of the current user's transaction categories."
    " Unarchiving an active category changes nothing, so the request is safe to"
    " repeat.",
    response_description="The active transaction category",
    responses={status.HTTP_404_NOT_FOUND: TRANSACTION_CATEGORY_NOT_FOUND},
)
def unarchive_transaction_category(
    category_id: TransactionCategoryIdPath,
    transaction_category_repo: TransactionCategoryRepositoryDep,
    user: CurrentUserDep,
) -> TransactionCategoryResponse:
    """Unarchive one of the current user's transaction categories.

    An active category is left unchanged.

    Args:
        category_id: The id of the transaction category to unarchive.
        transaction_category_repo: The repository the category is stored in.
        user: The current user.

    Returns:
        The active transaction category.
    """
    category = transaction_categories.unarchive_transaction_category(
        transaction_category_repo, user.id, category_id
    )
    return TransactionCategoryResponse.from_transaction_category(category)


def _name_conflict_problem(
    error: transaction_categories.TransactionCategoryNameConflictError,
) -> ProblemError:
    """Build the name conflict problem for a transaction category's name.

    Args:
        error: The conflict, naming the category that already has the name.

    Returns:
        The problem, with ``existing`` naming that category.
    """
    return ProblemError(
        NAME_CONFLICT,
        f"A transaction category named '{error.existing.name}' already exists.",
        existing=TransactionCategoryReference.from_transaction_category(error.existing),
    )
