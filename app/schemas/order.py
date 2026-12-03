from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# Every order status, in lifecycle order: placed → preparing → ready → out_for_delivery → delivered,
# with cancelled as the way out. Code refers to these names, never to the strings themselves.
# The allowed moves between them are ORDER_TRANSITIONS in app/services/order_service.py.
PLACED = "placed"
PREPARING = "preparing"
READY = "ready"
OUT_FOR_DELIVERY = "out_for_delivery"
DELIVERED = "delivered"
CANCELLED = "cancelled"

ORDER_STATUSES = (PLACED, PREPARING, READY, OUT_FOR_DELIVERY, DELIVERED, CANCELLED)

OrderStatus = Literal[ORDER_STATUSES]


class OrderItem(BaseModel):
    """One order line: a snapshot of the menu item's name and price at checkout."""

    menu_item_id: int
    name: str = Field(description="Item name at checkout.")
    unit_price: float = Field(description="Menu price at checkout.")
    quantity: int
    line_total: float = Field(description="`unit_price × quantity`, rounded to 2 decimals.")


class Order(BaseModel):
    """A saved order. Names, prices and the delivery address are snapshots taken at checkout,
    so later menu or profile changes never change an existing order."""

    id: int = Field(description="Stable, server-assigned identifier.")
    customer_id: int
    cart_id: int = Field(description="The cart this order was placed from. Each cart becomes at most one order.")
    restaurant_id: int
    items: list[OrderItem]
    subtotal: float = Field(description="Sum of the line totals.")
    total: float = Field(description="Amount paid. Equals the subtotal (no delivery fee or tax yet).")
    delivery_address: str = Field(description="The customer's delivery address at checkout.")
    status: OrderStatus = Field(
        description=(
            "Where the order is in its lifecycle: `placed` → `preparing` → `ready` → `out_for_delivery` → "
            "`delivered`, or `cancelled` from `placed` or `preparing`. Every new order starts as `placed`."
        )
    )
    created_at: datetime = Field(description="When the order was placed (UTC).")
    updated_at: datetime | None = Field(
        default=None, description="When the status last changed (UTC); null while the order is still as placed."
    )


# Statuses a manager sets with `PATCH /orders/{id}/status`. `cancelled` has its own endpoint
# (`POST /orders/{id}/cancel`), and `out_for_delivery`/`delivered` belong to the delivery workflow.
MANAGER_SET_STATUSES = (PREPARING, READY)


class OrderStatusUpdate(BaseModel):
    """Body of `PATCH /orders/{order_id}/status`."""

    model_config = ConfigDict(extra="forbid", json_schema_extra={"example": {"status": PREPARING}})

    status: Literal[MANAGER_SET_STATUSES] = Field(
        description="The next status: `preparing` (from `placed`) or `ready` (from `preparing`)."
    )
