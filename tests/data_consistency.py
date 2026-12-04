import json
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from app.schemas.cart import MAX_QUANTITY, Cart
from app.schemas.customer import Customer
from app.schemas.delivery import ACTIVE_DELIVERY_STATUSES, CANCELLED, PENDING, Delivery
from app.schemas.menu_item import MenuItem
from app.schemas.order import Order
from app.schemas.restaurant import Restaurant
from app.services.favourite_service import FAVOURITES_FIELD

SCHEMAS = {
    "restaurants": Restaurant,
    "menu_items": MenuItem,
    "customers": Customer,
    "carts": Cart,
    "orders": Order,
    "deliveries": Delivery,
}


def load_and_check(data_dir: Path) -> dict[str, dict[int, dict]]:
    data = {}
    for name, schema in SCHEMAS.items():
        records = json.loads((data_dir / f"{name}.json").read_text(encoding="utf-8"))
        assert len({record["id"] for record in records}) == len(records), f"{name}: repeated id"
        for record in records:
            schema.model_validate(record)
        data[name] = {record["id"]: record for record in records}

    for item in data["menu_items"].values():
        assert item["restaurant_id"] in data["restaurants"]

    # Favourites are stored on the account; an account without the field has none
    for customer in data["customers"].values():
        favourites = customer.get(FAVOURITES_FIELD, [])
        assert len(favourites) == len(set(favourites)), f"customer {customer['id']} saves a restaurant twice"
        assert all(restaurant_id in data["restaurants"] for restaurant_id in favourites)

    active_customers = []
    for cart in data["carts"].values():
        assert cart["customer_id"] in data["customers"]
        if cart["status"] == "active":
            active_customers.append(cart["customer_id"])
        if cart["items"]:
            assert cart["restaurant_id"] in data["restaurants"]
        else:
            assert cart["restaurant_id"] is None
        for line in cart["items"]:
            assert set(line) == {"menu_item_id", "quantity"}
            assert type(line["quantity"]) is int and 1 <= line["quantity"] <= MAX_QUANTITY
            assert data["menu_items"][line["menu_item_id"]]["restaurant_id"] == cart["restaurant_id"]
    assert len(active_customers) == len(set(active_customers)), "a customer has two active carts"

    ordered_carts = []
    for order in data["orders"].values():
        assert order["customer_id"] in data["customers"]
        assert order["restaurant_id"] in data["restaurants"]
        cart = data["carts"][order["cart_id"]]
        ordered_carts.append(cart["id"])
        assert cart["status"] == "checked_out"
        assert (cart["customer_id"], cart["restaurant_id"]) == (order["customer_id"], order["restaurant_id"])
        assert [(line["menu_item_id"], line["quantity"]) for line in order["items"]] == [
            (line["menu_item_id"], line["quantity"]) for line in cart["items"]
        ]
        for line in order["items"]:
            assert data["menu_items"][line["menu_item_id"]]["restaurant_id"] == order["restaurant_id"]
            expected = (Decimal(str(line["unit_price"])) * line["quantity"]).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            assert expected == Decimal(str(line["line_total"]))
        total = sum(Decimal(str(line["line_total"])) for line in order["items"])
        assert total == Decimal(str(order["subtotal"])) == Decimal(str(order["total"]))
    assert len(ordered_carts) == len(set(ordered_carts)), "a cart became two orders"

    active_orders = []
    for delivery in data["deliveries"].values():
        label = f"delivery {delivery['id']}"
        assert delivery["order_id"] in data["orders"], f"{label}: no such order"
        driver_id, status = delivery["driver_id"], delivery["status"]
        if driver_id is not None:
            account = data["customers"].get(driver_id)
            assert account is not None and account["role"] == "driver", f"{label}: {driver_id} is not a driver"
        # No driver while pending; always one once assigned. A cancelled delivery may have either.
        if status == PENDING:
            assert driver_id is None, f"{label}: driver_id does not match status {status!r}"
        elif status != CANCELLED:
            assert driver_id is not None, f"{label}: driver_id does not match status {status!r}"
        if status in ACTIVE_DELIVERY_STATUSES:
            active_orders.append(delivery["order_id"])
    assert len(active_orders) == len(set(active_orders)), "an order has two active deliveries"

    return data
