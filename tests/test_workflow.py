"""5.2 (#50): representative data and the customer-to-order workflow.

Adapted from Zay Lin Myat's retained implementation in commit 96d7b74 (closed PR #86).
These checks exercise API behavior and persisted relationships, without depending on route internals.
"""

import shutil

import pytest
from data_consistency import load_and_check

from app.core.config import BASE_DIR
from app.core.security import create_access_token
from app.schemas.order import ORDER_STATUSES

DATA = BASE_DIR / "data"


def test_representative_data_has_valid_relationships_and_totals():
    data = load_and_check(DATA)
    for name, records in data.items():
        # Notifications are created by status changes, so the seed starts with none
        if name != "notifications":
            assert records, f"{name}.json has no representative records"


@pytest.fixture
def seeded_demo(isolated_data, tmp_path):
    """Opt into committed cart/order/delivery history; ordinary tests start with empty history."""
    for name in ("carts.json", "orders.json", "deliveries.json"):
        shutil.copy(DATA / name, tmp_path / name)


def test_representative_data_supports_a_real_login_and_checkout(client, seeded_demo):
    login = client.post(
        "/auth/login", json={"email": "ben.carter@example.com", "password": "Ben-demo-2026"}
    )
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    cart = client.get("/cart", headers=headers)
    assert cart.status_code == 200
    assert cart.json()["id"] == 3
    assert cart.json()["total"] == 15.27
    history = client.get("/orders", headers=headers)
    assert history.status_code == 200
    # Ben's past orders (9.4), newest first: one in each status from placed to delivered, plus a cancelled one
    assert [order["id"] for order in history.json()] == [9, 8, 7, 6, 5, 3, 1]

    checkout = client.post("/checkout", headers=headers)
    assert checkout.status_code == 201
    order = checkout.json()
    assert (order["id"], order["cart_id"], order["total"], order["status"]) == (10, 3, 15.27, "placed")
    assert client.get(f"/orders/{order['id']}", headers=headers).json() == order
    assert [row["id"] for row in client.get("/orders", headers=headers).json()] == [10, 9, 8, 7, 6, 5, 3, 1]


def test_representative_orders_cover_every_status_and_non_empty_reports(client, seeded_demo):
    """9.4 (#140): the committed orders can demonstrate every status and all three reports."""
    data = load_and_check(DATA)
    statuses = {order["status"] for order in data["orders"].values()}
    assert statuses == set(ORDER_STATUSES)

    manager = {"Authorization": f"Bearer {create_access_token(4)}"}
    revenue = client.get("/reports/revenue-by-restaurant", headers=manager).json()
    assert [(row["restaurant_id"], row["revenue"]) for row in revenue] == [(1, "45.97"), (2, "37.03")]
    assert client.get("/reports/top-items", headers=manager).json()[0]["name"] == "Crunchwrap Supreme"
    counts = client.get("/reports/orders-by-status", headers=manager).json()
    assert all(row["count"] > 0 for row in counts)


def test_full_customer_to_order_workflow(client):
    account = {
        "name": "Jordan Lee",
        "email": "jordan.lee@example.com",
        "password": "correct-horse-battery",
        "delivery_address": "1200 Academy Way, Kelowna",
    }
    registered = client.post("/customers", json=account)
    assert registered.status_code == 201
    login = client.post("/auth/login", json={"email": account["email"], "password": account["password"]})
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert client.get("/customers/me", headers=headers).json() == registered.json()

    restaurants = client.get("/restaurants", params={"is_open": True})
    assert restaurants.status_code == 200
    assert any(restaurant["id"] == 1 for restaurant in restaurants.json())
    menu = client.get("/restaurants/1/menu")
    assert menu.status_code == 200
    items = [item for item in menu.json() if item["is_available"] and item["is_active"]]
    first, second = items[:2]

    empty_cart = client.get("/cart", headers=headers)
    assert empty_cart.status_code == 200 and empty_cart.json()["items"] == []
    for item in (first, second):
        added = client.post("/cart/items", json={"menu_item_id": item["id"], "quantity": 1}, headers=headers)
        assert added.status_code == 200
    updated = client.patch(f"/cart/items/{first['id']}", json={"quantity": 2}, headers=headers)
    assert updated.status_code == 200
    cart = updated.json()
    expected_total = round(first["price"] * 2 + second["price"], 2)
    assert cart["total"] == expected_total

    checkout = client.post("/checkout", headers=headers)
    assert checkout.status_code == 201
    order = checkout.json()
    assert (order["customer_id"], order["cart_id"], order["restaurant_id"]) == (
        registered.json()["id"], cart["id"], 1
    )
    assert order["total"] == expected_total
    assert order["delivery_address"] == account["delivery_address"]
    assert [(line["menu_item_id"], line["quantity"]) for line in order["items"]] == [
        (first["id"], 2), (second["id"], 1)
    ]
    retrieved = client.get(f"/orders/{order['id']}", headers=headers)
    assert retrieved.status_code == 200 and retrieved.json() == order
    history = client.get("/orders", headers=headers)
    assert history.status_code == 200 and history.json() == [order]
    new_cart = client.get("/cart", headers=headers)
    assert new_cart.status_code == 200
    assert new_cart.json()["id"] != cart["id"] and new_cart.json()["items"] == []


# What a delivery's status means for its order (7.3 keeps them in step)
ORDER_STATUS_FOR_DELIVERY = {
    "pending": "ready",
    "assigned": "ready",
    "picked_up": "out_for_delivery",
    "delivered": "delivered",
}


def test_representative_deliveries_match_their_orders():
    """9.4 (#140): every demo delivery is in step with its order, and every order that has left the
    kitchen has a delivery, so the delivery scenarios can start from the committed data."""
    data = load_and_check(DATA)
    deliveries = {delivery["order_id"]: delivery for delivery in data["deliveries"].values()}

    for order_id, delivery in deliveries.items():
        assert data["orders"][order_id]["status"] == ORDER_STATUS_FOR_DELIVERY[delivery["status"]], order_id
    for order in data["orders"].values():
        if order["status"] in ("out_for_delivery", "delivered"):
            assert order["id"] in deliveries, f"order {order['id']} is {order['status']} without a delivery"

    statuses = {delivery["status"] for delivery in deliveries.values()}
    assert {"pending", "picked_up", "delivered"} <= statuses
    # The demo driver (Eli) has deliveries to show; a pending one is waiting for a driver
    assert {delivery["driver_id"] for delivery in deliveries.values()} == {5, None}


def test_representative_status_times_follow_the_order_lifecycle():
    """Orders still as placed have no status change yet; every other order changed after it was placed,
    and a delivery is never older than its order."""
    data = load_and_check(DATA)
    for order in data["orders"].values():
        if order["status"] == "placed":
            assert order.get("updated_at") is None, order["id"]
        else:
            assert order["updated_at"] > order["created_at"], order["id"]
    for delivery in data["deliveries"].values():
        order = data["orders"][delivery["order_id"]]
        assert order["created_at"] < delivery["created_at"] <= delivery["updated_at"], delivery["id"]

