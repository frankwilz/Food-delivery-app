"""Delivery endpoints (7.4). The rules live in `DeliveryService`; these routes only check who is signed in
and which role they have, then hand over. Every refusal uses the shared `{"detail": ...}` error format."""

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Path, Query, status

from app.api.dependencies import MANAGER_ONLY, get_current_customer, get_delivery_service, require_manager, require_roles
from app.schemas.customer import DRIVER, MANAGER
from app.schemas.delivery import (
    Delivery,
    DeliveryCreate,
    DeliveryStatus,
    DeliveryStatusUpdate,
    Driver,
    DriverAssignment,
    DriverDelivery,
)
from app.schemas.error import ErrorResponse
from app.services.delivery_service import DeliveryService

router = APIRouter(tags=["deliveries"])

require_driver = require_roles(DRIVER)
require_driver_or_manager = require_roles(MANAGER, DRIVER)

UNAUTHORIZED = {401: {"model": ErrorResponse, "description": "The token is missing, invalid or expired"}}
SIGNED_IN = {
    **UNAUTHORIZED,
    403: {"model": ErrorResponse, "description": "The account has been deactivated"},
}
DRIVER_ONLY = {
    **UNAUTHORIZED,
    403: {"model": ErrorResponse, "description": "The account is not a driver, or has been deactivated"},
}
DRIVER_OR_MANAGER = {
    **UNAUTHORIZED,
    403: {
        "model": ErrorResponse,
        "description": "The account is a customer or deactivated, or a driver tried to cancel",
    },
}
DELIVERY_NOT_FOUND = {404: {"model": ErrorResponse, "description": "No such delivery for this account"}}

ORDER_ID = Annotated[int, Path(description="The order's identifier.")]
DELIVERY_ID = Annotated[int, Path(description="The delivery's identifier.")]


@router.post(
    "/orders/{order_id}/delivery",
    response_model=Delivery,
    status_code=status.HTTP_201_CREATED,
    summary="Create the delivery of a ready order (manager)",
    description=(
        "**Manager only.** Creates the delivery of an order that is `ready`: `pending` without a driver, or "
        "`assigned` when the body names one (`{\"driver_id\": 5}`). The body can be left out. An order has at "
        "most one active delivery; cancel it before creating another. The order itself stays `ready` until "
        "the driver picks the food up."
    ),
    responses={
        **MANAGER_ONLY,
        404: {"model": ErrorResponse, "description": "No such order, or no such driver"},
        409: {
            "model": ErrorResponse,
            "description": "The order is not ready, already has an active delivery, or the account is not an active driver",
        },
    },
    dependencies=[Depends(require_manager)],
)
def create_delivery(
    order_id: ORDER_ID,
    body: Annotated[DeliveryCreate | None, Body()] = None,
    service: DeliveryService = Depends(get_delivery_service),
):
    return service.create_for_order(order_id, body.driver_id if body else None)


@router.get(
    "/orders/{order_id}/delivery",
    response_model=Delivery,
    summary="Get an order's delivery",
    description=(
        "The order's current delivery: the active one, or else the most recent (e.g. after a cancellation). "
        "A customer can ask about their own orders, a manager about any order; another customer's order is "
        "404, as for `GET /orders/{order_id}`. Customers use this to follow their delivery."
    ),
    responses={**SIGNED_IN, 404: {"model": ErrorResponse, "description": "No such order for this account, or no delivery yet"}},
)
def get_order_delivery(
    order_id: ORDER_ID,
    account: dict = Depends(get_current_customer),
    service: DeliveryService = Depends(get_delivery_service),
):
    return service.get_for_order(account, order_id)


@router.get(
    "/deliveries",
    response_model=list[Delivery],
    summary="List every delivery (manager)",
    description="**Manager only.** Every delivery, newest first. Pass `status` to list only deliveries in that status.",
    responses=MANAGER_ONLY,
    dependencies=[Depends(require_manager)],
)
def list_deliveries(
    status: Annotated[DeliveryStatus | None, Query(description="Only deliveries in this status.")] = None,
    service: DeliveryService = Depends(get_delivery_service),
):
    return service.list_all(status)


# Declared before /deliveries/{delivery_id}, so "mine" is not read as a delivery id
@router.get(
    "/deliveries/mine",
    response_model=list[DriverDelivery],
    summary="List my deliveries (driver)",
    description=(
        "**Driver only.** The deliveries assigned to the signed-in driver, newest first, each with the "
        "`restaurant_id` to collect from and the `delivery_address` saved at checkout. Other drivers' "
        "deliveries are never included."
    ),
    responses=DRIVER_ONLY,
)
def list_my_deliveries(
    driver: dict = Depends(require_driver),
    service: DeliveryService = Depends(get_delivery_service),
):
    return service.list_for_driver(driver["id"])


@router.get(
    "/deliveries/{delivery_id}",
    response_model=Delivery,
    summary="Get one delivery",
    description=(
        "A manager can read any delivery, a driver only those assigned to them, and a customer only the "
        "deliveries of their own orders. Anything else is 404, so other ids are not revealed."
    ),
    responses={**SIGNED_IN, **DELIVERY_NOT_FOUND},
)
def get_delivery(
    delivery_id: DELIVERY_ID,
    account: dict = Depends(get_current_customer),
    service: DeliveryService = Depends(get_delivery_service),
):
    return service.get_for_account(account, delivery_id)


@router.patch(
    "/deliveries/{delivery_id}/driver",
    response_model=Delivery,
    summary="Assign or change the driver (manager)",
    description=(
        "**Manager only.** Sets the driver of a `pending` delivery, which becomes `assigned`, or changes the "
        "driver of an `assigned` one. The account must be an active driver. Once the food is picked up the "
        "driver can no longer change."
    ),
    responses={
        **MANAGER_ONLY,
        404: {"model": ErrorResponse, "description": "No such delivery, or no such driver"},
        409: {
            "model": ErrorResponse,
            "description": "The delivery is past `assigned`, or the account is not an active driver",
        },
    },
    dependencies=[Depends(require_manager)],
)
def assign_driver(
    delivery_id: DELIVERY_ID,
    body: DriverAssignment,
    service: DeliveryService = Depends(get_delivery_service),
):
    return service.assign_driver(delivery_id, body.driver_id)


@router.patch(
    "/deliveries/{delivery_id}/status",
    response_model=Delivery,
    summary="Advance a delivery (assigned driver or manager)",
    description=(
        "Moves a delivery along its lifecycle and keeps the order in step: `picked_up` sets the order "
        "`out_for_delivery`, and `delivered` sets it `delivered`. The **assigned driver** or a **manager** can "
        "do both; only a manager can cancel a `pending` or `assigned` delivery (the order stays `ready`). "
        "Another driver's delivery is 404. Any move the delivery or order transition table does not allow is "
        "409 and changes nothing."
    ),
    responses={
        **DRIVER_OR_MANAGER,
        **DELIVERY_NOT_FOUND,
        409: {"model": ErrorResponse, "description": "The delivery or its order cannot make this move"},
    },
)
def update_delivery_status(
    delivery_id: DELIVERY_ID,
    body: DeliveryStatusUpdate,
    account: dict = Depends(require_driver_or_manager),
    service: DeliveryService = Depends(get_delivery_service),
):
    return service.update_status(account, delivery_id, body.status)


@router.get(
    "/drivers",
    response_model=list[Driver],
    summary="List drivers (manager)",
    description="**Manager only.** The active drivers that can be assigned to a delivery, by id.",
    responses=MANAGER_ONLY,
    dependencies=[Depends(require_manager)],
)
def list_drivers(service: DeliveryService = Depends(get_delivery_service)):
    return service.list_drivers()
