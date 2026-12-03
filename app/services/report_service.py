"""Read-only reports built from the order snapshots in data/orders.json.

Every figure comes from what was saved at checkout (item names, quantities and totals), so a menu
item renamed, repriced or deactivated later still reports as it was ordered. Nothing here writes a file.

Rules (also in the README's Reports section):
- Revenue counts `delivered` orders only. Cancelled and in-progress orders never count.
- Top items count every order except `cancelled` ones: an order still on its way is real demand.
- Order counts list every status in `ORDER_STATUSES`, including those with no orders.
- Ties: the larger amount or count first, then the smaller id (or status name, for the counts).
"""

from collections import Counter, defaultdict
from decimal import ROUND_HALF_UP, Decimal

from app.repositories.order_repository import OrderRepository
from app.repositories.restaurant_repository import RestaurantRepository
from app.schemas.order import CANCELLED, DELIVERED, ORDER_STATUSES
from app.services.pricing import CENT


class ReportService:
    def __init__(self, order_repository: OrderRepository, restaurant_repository: RestaurantRepository):
        self.order_repository = order_repository
        self.restaurant_repository = restaurant_repository

    def revenue_by_restaurant(self) -> list[dict]:
        """Revenue per restaurant from delivered orders, largest first. Restaurants with none are left out."""
        revenue: dict[int, Decimal] = defaultdict(Decimal)
        delivered: Counter[int] = Counter()
        for order in self.order_repository.get_all():
            if order["status"] != DELIVERED:
                continue
            # str() first, so 35.97 becomes Decimal("35.97") rather than its binary approximation
            revenue[order["restaurant_id"]] += Decimal(str(order["total"]))
            delivered[order["restaurant_id"]] += 1

        # Order snapshots keep only the restaurant id, so the name is today's (None if the record is gone)
        names = {restaurant["id"]: restaurant["name"] for restaurant in self.restaurant_repository.get_all()}
        rows = [
            {
                "restaurant_id": restaurant_id,
                "restaurant_name": names.get(restaurant_id),
                "delivered_orders": delivered[restaurant_id],
                "revenue": amount.quantize(CENT, rounding=ROUND_HALF_UP),
            }
            for restaurant_id, amount in revenue.items()
        ]
        return sorted(rows, key=lambda row: (-row["revenue"], row["restaurant_id"]))

    def top_items(self) -> list[dict]:
        """Total quantity ordered per menu item across non-cancelled orders, most ordered first."""
        quantities: Counter[int] = Counter()
        latest: dict[int, tuple] = {}  # menu item id -> ((created_at, order id), name, restaurant id)
        for order in self.order_repository.get_all():
            if order["status"] == CANCELLED:
                continue
            placed = (order["created_at"], order["id"])
            for line in order["items"]:
                item_id = line["menu_item_id"]
                quantities[item_id] += line["quantity"]
                # An item renamed between orders reports under the name of its newest snapshot
                if item_id not in latest or placed > latest[item_id][0]:
                    latest[item_id] = (placed, line["name"], order["restaurant_id"])

        rows = [
            {
                "menu_item_id": item_id,
                "name": latest[item_id][1],
                "restaurant_id": latest[item_id][2],
                "quantity": quantity,
            }
            for item_id, quantity in quantities.items()
        ]
        return sorted(rows, key=lambda row: (-row["quantity"], row["menu_item_id"]))

    def orders_by_status(self) -> list[dict]:
        """How many orders are in each status, every status included, most orders first."""
        counts = Counter(order["status"] for order in self.order_repository.get_all())
        # Only known statuses are reported, so an unexpected value in the file cannot add a row
        rows = [{"status": status, "count": counts[status]} for status in ORDER_STATUSES]
        return sorted(rows, key=lambda row: (-row["count"], row["status"]))
