from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.order import ORDER_STATUSES

OrderStatus = Literal[ORDER_STATUSES]


class RestaurantRevenue(BaseModel):
    """One row of `GET /reports/revenue-by-restaurant`."""

    restaurant_id: int
    restaurant_name: str | None = Field(
        description="The restaurant's current name, or null if its record no longer exists."
    )
    delivered_orders: int = Field(description="How many delivered orders the revenue comes from.")
    revenue: Decimal = Field(
        description="Sum of the delivered orders' totals, exact to 2 decimals and sent as a string, e.g. `\"35.97\"`."
    )


class TopItem(BaseModel):
    """One row of `GET /reports/top-items`."""

    menu_item_id: int
    name: str = Field(description="The item's name in its newest order snapshot.")
    restaurant_id: int
    quantity: int = Field(description="Total quantity ordered, cancelled orders excluded.")


class StatusCount(BaseModel):
    """One row of `GET /reports/orders-by-status`."""

    status: OrderStatus
    count: int = Field(description="Number of orders in this status; 0 if there are none.")
