"""Version 1 of the API.

The current-user resolver runs in front of every request, whether or not
its endpoint asks for the user.
"""

from fastapi import APIRouter, status

from app.api.openapi import documented_problem
from app.api.routing import SingleValueRoute
from app.api.v1 import (
    item_categories,
    items,
    payees,
    tags,
    transaction_categories,
    users,
)

router = APIRouter(
    prefix="/api/v1",
    route_class=SingleValueRoute,
    responses={
        status.HTTP_403_FORBIDDEN: documented_problem(
            "The current user is not authorised"
        )
    },
)
router.include_router(item_categories.router)
router.include_router(items.router)
router.include_router(payees.router)
router.include_router(tags.router)
router.include_router(transaction_categories.router)
router.include_router(users.router)
