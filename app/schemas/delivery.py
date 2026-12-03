from datetime import datetime
from typing import Literal, get_args

from pydantic import BaseModel, Field

# The delivery statuses in the order they happen. Kept in one place so no other code hard-codes
# the strings. Still to be confirmed against the order statuses agreed in #116 (6.1).
DeliveryStatus = Literal["pending", "assigned", "picked_up", "delivered"]
DELIVERY_STATUSES: tuple[str, ...] = get_args(DeliveryStatus)


class Delivery(BaseModel):
    """The delivery of one order, from waiting for a driver to handed over to the customer."""

    id: int = Field(description="Stable, server-assigned identifier. Never reused.")
    order_id: int = Field(description="The order being delivered. Each order has at most one delivery.")
    driver_id: int | None = Field(default=None, description="The assigned driver, or null while `pending`.")
    status: DeliveryStatus = Field(description="`pending` → `assigned` → `picked_up` → `delivered`.")
    created_at: datetime = Field(description="When the delivery was created (UTC).")
    updated_at: datetime = Field(description="When the delivery last changed (UTC).")
