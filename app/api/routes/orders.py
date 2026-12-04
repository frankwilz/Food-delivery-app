from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from app.api.dependencies import (
    MANAGER_ONLY,
    get_current_customer,
    get_order_service,
    require_manager,
    require_roles,
)
from app.schemas.customer import CUSTOMER, MANAGER
from app.schemas.error import ErrorResponse
from app.schemas.order import Order, OrderStatus, OrderStatusUpdate
from app.services.order_service import OrderService

router = APIRouter(tags=["orders"])

SIGNED_IN = {
    401: {"model": ErrorResponse, "description": "The token is missing, invalid or expired"},
    403: {"model": ErrorResponse, "description": "The customer account has been deactivated"},
}


@router.get(
    "/orders",
    response_model=list[Order],
    summary="List my orders",
    description="Returns the signed-in customer's orders, newest first. Other customers' orders are never included.",
    responses=SIGNED_IN,
)
def list_orders(customer: dict = Depends(get_current_customer), service: OrderService = Depends(get_order_service)):
    return service.list_for_customer(customer["id"])


# Declared before /orders/{order_id}, so "all" is not read as an order id
@router.get(
    "/orders/all",
    response_model=list[Order],
    summary="List every order (manager)",
    description=(
        "**Manager only.** Every customer's orders, newest first, for managing the order queue. Pass "
        "`status` to list only orders in that status, e.g. `?status=placed` for new orders. An empty list "
        "means no order matches."
    ),
    responses=MANAGER_ONLY,
    dependencies=[Depends(require_manager)],
)
def list_all_orders(
    status: Annotated[OrderStatus | None, Query(description="Only orders in this status.")] = None,
    service: OrderService = Depends(get_order_service),
):
    return service.list_all(status)


@router.get(
    "/orders/{order_id}",
    response_model=Order,
    summary="Get one order",
    description=(
        "Returns one of the signed-in customer's orders; an order that does not exist and an order that "
        "belongs to another customer both return 404. A **manager** can read any order. Item names, prices "
        "and the delivery address are as they were at checkout."
    ),
    responses={**SIGNED_IN, 404: {"model": ErrorResponse, "description": "No such order for this account"}},
)
def get_order(
    order_id: Annotated[
        int, Path(description="The order's identifier: one of the caller's own orders, or any order for a manager.")
    ],
    account: dict = Depends(get_current_customer),
    service: OrderService = Depends(get_order_service),
):
    return service.get_for_account(account, order_id)


ORDER_ID = Annotated[int, Path(description="The order's identifier.")]
ORDER_NOT_FOUND = {404: {"model": ErrorResponse, "description": "No order with this id"}}


@router.patch(
    "/orders/{order_id}/status",
    response_model=Order,
    summary="Advance an order's status (manager)",
    description=(
        "**Manager only.** Moves an order to its next kitchen status: `placed` → `preparing` → `ready`. "
        "Any other move (backwards, skipping a step, or from a final status) returns 409 and changes nothing. "
        "Only `status` and `updated_at` change; items, prices, totals and the delivery address are never "
        "rewritten. Cancelling uses `POST /orders/{order_id}/cancel`; `out_for_delivery` and `delivered` are "
        "set by the delivery workflow."
    ),
    responses={
        **MANAGER_ONLY,
        **ORDER_NOT_FOUND,
        409: {"model": ErrorResponse, "description": "The transition table does not allow this move"},
    },
    dependencies=[Depends(require_manager)],
)
def change_order_status(
    order_id: ORDER_ID,
    body: OrderStatusUpdate,
    service: OrderService = Depends(get_order_service),
):
    return service.change_status(order_id, body.status)


@router.post(
    "/orders/{order_id}/cancel",
    response_model=Order,
    summary="Cancel an order",
    description=(
        "Cancels an order that has not been prepared yet. A **customer** can cancel their own order while it "
        "is `placed`; another customer's order returns 404, as for reads. A **manager** can cancel any order "
        "that is `placed` or `preparing`. Once an order is `ready` (or later, or already cancelled) it cannot "
        "be cancelled: 409, nothing changes. The cancelled order is kept with its snapshot and can still be "
        "retrieved. Drivers get 403."
    ),
    responses={
        401: {"model": ErrorResponse, "description": "The token is missing, invalid or expired"},
        403: {"model": ErrorResponse, "description": "The account is a driver, or has been deactivated"},
        404: {"model": ErrorResponse, "description": "No such order (for a customer: no such order of theirs)"},
        409: {"model": ErrorResponse, "description": "The order can no longer be cancelled"},
    },
)
def cancel_order(
    order_id: ORDER_ID,
    account: dict = Depends(require_roles(CUSTOMER, MANAGER)),
    service: OrderService = Depends(get_order_service),
):
    return service.cancel(account, order_id)
