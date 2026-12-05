from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

# Every notification type. Code refers to these names, never to the strings themselves.
# Which event creates each one, for whom, and its message: app/services/notifier.py.
ORDER_PLACED = "order_placed"
NEW_ORDER = "new_order"
ORDER_PREPARING = "order_preparing"
ORDER_READY = "order_ready"
ORDER_CANCELLED = "order_cancelled"
ORDER_CANCELLED_BY_CUSTOMER = "order_cancelled_by_customer"
DRIVER_ASSIGNED = "driver_assigned"
DELIVERY_ASSIGNED = "delivery_assigned"
DELIVERY_REASSIGNED = "delivery_reassigned"
ORDER_OUT_FOR_DELIVERY = "order_out_for_delivery"
ORDER_DELIVERED = "order_delivered"
DELIVERY_CANCELLED = "delivery_cancelled"

NOTIFICATION_TYPES = (
    ORDER_PLACED,
    NEW_ORDER,
    ORDER_PREPARING,
    ORDER_READY,
    ORDER_CANCELLED,
    ORDER_CANCELLED_BY_CUSTOMER,
    DRIVER_ASSIGNED,
    DELIVERY_ASSIGNED,
    DELIVERY_REASSIGNED,
    ORDER_OUT_FOR_DELIVERY,
    ORDER_DELIVERED,
    DELIVERY_CANCELLED,
)

NotificationType = Literal[NOTIFICATION_TYPES]

# How many notifications GET /notifications returns by default, and at most
DEFAULT_LIMIT = 50
MAX_LIMIT = 100


class Notification(BaseModel):
    """A message for one account about a change to an order or delivery. Only its recipient can read it."""

    id: int = Field(description="Stable, server-assigned identifier.")
    recipient_id: int = Field(description="The account this notification is for (always the caller).")
    type: NotificationType = Field(description="What happened, e.g. `order_preparing` or `delivery_assigned`.")
    message: str = Field(description="A short, plain-text message to show as it is.")
    order_id: int = Field(description="The order this is about.")
    delivery_id: int | None = Field(default=None, description="The delivery this is about, for delivery events.")
    created_at: datetime = Field(description="When it was created (UTC).")
    is_read: bool = Field(description="False until the recipient marks it read.")


class UnreadCount(BaseModel):
    unread: int = Field(description="How many of the caller's notifications are unread.")


class MarkAllReadResult(BaseModel):
    marked_read: int = Field(description="How many notifications this request marked read (0 if none were unread).")
