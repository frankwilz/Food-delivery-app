from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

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
