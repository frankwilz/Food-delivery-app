from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# DELIVERED and CANCELLED are the same words as the order statuses, so they are taken from the
# order schema rather than written twice (tests/test_order_statuses.py checks for that).
from app.schemas.order import CANCELLED, DELIVERED

# Every delivery status, in lifecycle order: pending → assigned → picked_up → delivered, with
# cancelled as the way out. Code refers to these names, never to the strings themselves.
# Moving to picked_up sets the order to out_for_delivery, and delivered sets it to delivered (7.3).
PENDING = "pending"
ASSIGNED = "assigned"
PICKED_UP = "picked_up"

DELIVERY_STATUSES = (PENDING, ASSIGNED, PICKED_UP, DELIVERED, CANCELLED)

# A delivery still in progress. An order has at most one of these at a time (7.2); a cancelled
# delivery can be followed by a new one.
ACTIVE_DELIVERY_STATUSES = (PENDING, ASSIGNED, PICKED_UP)

DeliveryStatus = Literal[DELIVERY_STATUSES]


class Delivery(BaseModel):
    """The delivery of one order, from waiting for a driver to handed over to the customer."""

    id: int = Field(description="Stable, server-assigned identifier. Never reused.")
    order_id: int = Field(description="The order being delivered.")
    driver_id: int | None = Field(
        default=None, description="The assigned driver (an account with the `driver` role), or null while `pending`."
    )
    status: DeliveryStatus = Field(
        description="`pending` → `assigned` → `picked_up` → `delivered`, or `cancelled`."
    )
    created_at: datetime = Field(description="When the delivery was created (UTC).")
    updated_at: datetime = Field(description="When the delivery last changed (UTC).")


class DriverDelivery(Delivery):
    """A delivery as its driver sees it in `GET /deliveries/mine`: with where to collect and deliver it.
    Both come from the order's checkout snapshot, since a driver cannot read the order itself."""

    restaurant_id: int = Field(description="Where to pick the order up.")
    delivery_address: str = Field(description="Where to deliver it, as saved at checkout.")


class DeliveryCreate(BaseModel):
    """Body of `POST /orders/{order_id}/delivery`. It may be left out entirely."""

    model_config = ConfigDict(extra="forbid", json_schema_extra={"example": {"driver_id": 5}})

    driver_id: int | None = Field(
        default=None, description="Assign this driver straight away (`assigned`); leave out for `pending`."
    )


class DriverAssignment(BaseModel):
    """Body of `PATCH /deliveries/{delivery_id}/driver`."""

    model_config = ConfigDict(extra="forbid", json_schema_extra={"example": {"driver_id": 5}})

    driver_id: int = Field(description="An active account with the `driver` role.")


# Statuses set with `PATCH /deliveries/{delivery_id}/status`. `assigned` is set by assigning a driver.
STATUS_UPDATE_STATUSES = (PICKED_UP, DELIVERED, CANCELLED)


class DeliveryStatusUpdate(BaseModel):
    """Body of `PATCH /deliveries/{delivery_id}/status`."""

    model_config = ConfigDict(extra="forbid", json_schema_extra={"example": {"status": PICKED_UP}})

    status: Literal[STATUS_UPDATE_STATUSES] = Field(
        description=(
            "`picked_up` (from `assigned`, sets the order `out_for_delivery`), `delivered` (from `picked_up`, "
            "sets the order `delivered`) or `cancelled` (manager only, from `pending` or `assigned`)."
        )
    )


class Driver(BaseModel):
    """A driver a manager can assign, from `GET /drivers`."""

    id: int
    name: str
