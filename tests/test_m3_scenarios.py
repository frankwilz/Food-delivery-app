"""9.5 (#141): end-to-end tests for the five Milestone 3 scenarios.

Each scenario runs through the HTTP API only, signing in with the demo accounts through
`POST /auth/login`, exactly as the browser does. The data is isolated: conftest.py gives every test its
own copy of the data files, with no carts, orders or deliveries yet, so these tests never touch data/.
CI runs them with the rest of the suite (`python -m pytest` in .github/workflows/tests.yml).

1. Standard fulfillment: cart → checkout → status progression → delivery → delivered → reports include it
2. An item becomes unavailable before checkout → rejected, no partial order
3. A menu price change → checkout uses the current price
4. An address change → new orders use the new address, old orders keep the old one
5. An eligible cancel works; invalid transitions are rejected
"""

from decimal import Decimal

import pytest

from app.core import config
from data_consistency import load_and_check

# The demo accounts (README "Representative Data")
ANA = ("ana.souza@example.com", "Ana-demo-2026")  # customer
DEV = ("dev.patel@example.com", "Dev-demo-2026")  # manager
ELI = ("eli.nguyen@example.com", "Eli-demo-2026")  # driver
ELI_ID = 5
RESTAURANT = 1
PIZZA, SALAD = 1, 2  # both on restaurant 1's menu, available


def login(client, account: tuple[str, str]) -> dict:
    email, password = account
    response = client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.json()
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def ana(client):
    return login(client, ANA)


@pytest.fixture
def dev(client):
    return login(client, DEV)


@pytest.fixture
def eli(client):
    return login(client, ELI)


def add(client, headers: dict, item_id: int, quantity: int = 1) -> dict:
    response = client.post("/cart/items", json={"menu_item_id": item_id, "quantity": quantity}, headers=headers)
    assert response.status_code == 200, response.json()
    return response.json()


def checkout(client, headers: dict) -> dict:
    response = client.post("/checkout", headers=headers)
    assert response.status_code == 201, response.json()
    return response.json()


def ok(response, status: int = 200) -> dict:
    assert response.status_code == status, response.json()
    return response.json()


def refused(response, status: int) -> str:
    """The shared error format, and the message."""
    assert response.status_code == status, response.json()
    assert set(response.json()) == {"detail"}
    return response.json()["detail"]


def data_files() -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted(config.ORDERS_FILE.parent.glob("*.json"))}


def set_status(client, dev: dict, order_id: int, status: str):
    return client.patch(f"/orders/{order_id}/status", json={"status": status}, headers=dev)


def test_scenario_1_standard_fulfillment_from_cart_to_reports(client, ana, dev, eli):
    # Cart and checkout (customer)
    add(client, ana, PIZZA, 2)
    cart = add(client, ana, SALAD, 1)
    order = checkout(client, ana)
    assert (order["status"], order["total"]) == ("placed", cart["total"])

    # The kitchen (manager)
    assert ok(set_status(client, dev, order["id"], "preparing"))["status"] == "preparing"
    assert ok(set_status(client, dev, order["id"], "ready"))["status"] == "ready"
    assert order["id"] in [o["id"] for o in ok(client.get("/orders/all?status=ready", headers=dev))]

    # The delivery: the manager creates it and picks the driver from the list
    assert {"id": ELI_ID, "name": "Eli Nguyen"} in ok(client.get("/drivers", headers=dev))
    delivery = ok(client.post(f"/orders/{order['id']}/delivery", json={"driver_id": ELI_ID}, headers=dev), 201)
    assert (delivery["status"], delivery["driver_id"]) == ("assigned", ELI_ID)

    # The driver sees it, with where to deliver, and moves it on
    mine = ok(client.get("/deliveries/mine", headers=eli))
    assert [(d["id"], d["delivery_address"]) for d in mine] == [(delivery["id"], order["delivery_address"])]
    ok(client.patch(f"/deliveries/{delivery['id']}/status", json={"status": "picked_up"}, headers=eli))
    assert ok(client.get(f"/orders/{order['id']}", headers=ana))["status"] == "out_for_delivery"
    done = ok(client.patch(f"/deliveries/{delivery['id']}/status", json={"status": "delivered"}, headers=eli))
    assert done["status"] == "delivered"

    # The customer sees it delivered, and the snapshot is as it was at checkout
    delivered = ok(client.get(f"/orders/{order['id']}", headers=ana))
    assert delivered["status"] == "delivered"
    assert {k: v for k, v in delivered.items() if k not in ("status", "updated_at")} == {
        k: v for k, v in order.items() if k not in ("status", "updated_at")
    }
    assert ok(client.get(f"/orders/{order['id']}/delivery", headers=ana))["status"] == "delivered"

    # The reports include it
    revenue = ok(client.get("/reports/revenue-by-restaurant", headers=dev))
    assert revenue == [{**revenue[0], "restaurant_id": RESTAURANT, "revenue": f"{Decimal(str(order['total'])):.2f}"}]
    top_items = {row["menu_item_id"]: row["quantity"] for row in ok(client.get("/reports/top-items", headers=dev))}
    assert top_items == {PIZZA: 2, SALAD: 1}
    counts = {row["status"]: row["count"] for row in ok(client.get("/reports/orders-by-status", headers=dev))}
    assert counts["delivered"] == 1 and sum(counts.values()) == 1

    # Every file still agrees with every other
    load_and_check(config.ORDERS_FILE.parent)


def test_scenario_2_item_made_unavailable_before_checkout_is_rejected_with_no_partial_order(client, ana, dev):
    add(client, ana, PIZZA, 1)
    cart_before = add(client, ana, SALAD, 1)

    ok(client.patch(f"/restaurants/{RESTAURANT}/menu/{SALAD}", json={"is_available": False}, headers=dev))
    before = data_files()

    message = refused(client.post("/checkout", headers=ana), 409)

    salad_name = next(line["name"] for line in cart_before["items"] if line["menu_item_id"] == SALAD)
    assert salad_name in message
    # No order, not even one with just the pizza, and the cart is untouched
    assert data_files() == before
    assert ok(client.get("/orders", headers=ana)) == []
    cart_after = ok(client.get("/cart", headers=ana))
    assert (cart_after["id"], [line["menu_item_id"] for line in cart_after["items"]]) == (cart_before["id"], [PIZZA, SALAD])
    assert next(line for line in cart_after["items"] if line["menu_item_id"] == SALAD)["is_orderable"] is False

    # Once the item is back, the same cart checks out
    ok(client.patch(f"/restaurants/{RESTAURANT}/menu/{SALAD}", json={"is_available": True}, headers=dev))
    assert checkout(client, ana)["cart_id"] == cart_before["id"]


def test_scenario_3_menu_price_change_before_checkout_uses_the_current_price(client, ana, dev):
    added_at = add(client, ana, PIZZA, 2)["items"][0]["unit_price"]
    new_price = round(added_at + 3.5, 2)

    ok(client.patch(f"/restaurants/{RESTAURANT}/menu/{PIZZA}", json={"price": new_price}, headers=dev))
    assert ok(client.get("/cart", headers=ana))["total"] == round(new_price * 2, 2)
    order = checkout(client, ana)

    assert (order["items"][0]["unit_price"], order["total"]) == (new_price, round(new_price * 2, 2))

    # A later price change never rewrites the saved order
    ok(client.patch(f"/restaurants/{RESTAURANT}/menu/{PIZZA}", json={"price": added_at}, headers=dev))
    assert ok(client.get(f"/orders/{order['id']}", headers=ana)) == order


def test_scenario_4_address_change_applies_to_new_orders_only(client, ana, dev, eli):
    old_address = ok(client.get("/customers/me", headers=ana))["delivery_address"]
    add(client, ana, PIZZA)
    first = checkout(client, ana)

    new_address = "3333 University Way, Kelowna"
    assert ok(client.patch("/customers/me", json={"delivery_address": new_address}, headers=ana))[
        "delivery_address"] == new_address
    add(client, ana, SALAD)
    second = checkout(client, ana)

    assert (first["delivery_address"], second["delivery_address"]) == (old_address, new_address)
    assert ok(client.get(f"/orders/{first['id']}", headers=ana))["delivery_address"] == old_address

    # The driver of the old order is sent to the old address, the address it was ordered to
    for status in ("preparing", "ready"):
        ok(set_status(client, dev, first["id"], status))
    ok(client.post(f"/orders/{first['id']}/delivery", json={"driver_id": ELI_ID}, headers=dev), 201)
    assert [d["delivery_address"] for d in ok(client.get("/deliveries/mine", headers=eli))] == [old_address]


def test_scenario_5_eligible_cancels_work_and_invalid_transitions_are_rejected(client, ana, dev, eli):
    # A customer cancels their own order while it is placed
    add(client, ana, PIZZA)
    placed = checkout(client, ana)
    assert ok(client.post(f"/orders/{placed['id']}/cancel", headers=ana))["status"] == "cancelled"

    # Once the kitchen has started, the customer cannot cancel, but the manager can
    add(client, ana, PIZZA)
    preparing = checkout(client, ana)
    ok(set_status(client, dev, preparing["id"], "preparing"))
    before = data_files()
    assert "can only cancel an order that is still 'placed'" in refused(
        client.post(f"/orders/{preparing['id']}/cancel", headers=ana), 409)
    assert data_files() == before
    assert ok(client.post(f"/orders/{preparing['id']}/cancel", headers=dev))["status"] == "cancelled"

    # Invalid moves are refused and change nothing
    add(client, ana, PIZZA)
    order = checkout(client, ana)
    before = data_files()
    refusals = [
        (set_status(client, dev, order["id"], "ready"), 409),  # skipping preparing
        (client.post(f"/orders/{order['id']}/delivery", headers=dev), 409),  # not ready yet
        (client.patch(f"/orders/{placed['id']}/status", json={"status": "preparing"}, headers=dev), 409),  # final
        (client.post(f"/orders/{placed['id']}/cancel", headers=ana), 409),  # already cancelled
        (set_status(client, dev, order["id"], "delivered"), 422),  # only the delivery workflow sets this
    ]
    for response, status in refusals:
        assert response.status_code == status, response.json()
    assert data_files() == before

    # From ready on, nobody can cancel, and the delivery cannot skip a step
    for status in ("preparing", "ready"):
        ok(set_status(client, dev, order["id"], status))
    assert "cannot move from 'ready' to 'cancelled'" in refused(
        client.post(f"/orders/{order['id']}/cancel", headers=dev), 409)
    delivery = ok(client.post(f"/orders/{order['id']}/delivery", json={"driver_id": ELI_ID}, headers=dev), 201)
    before = data_files()
    assert "cannot move from 'assigned' to 'delivered'" in refused(
        client.patch(f"/deliveries/{delivery['id']}/status", json={"status": "delivered"}, headers=eli), 409)
    assert "Only a manager" in refused(
        client.patch(f"/deliveries/{delivery['id']}/status", json={"status": "cancelled"}, headers=eli), 403)
    assert data_files() == before

    # Every cancelled order is kept with its snapshot and can still be read
    history = {o["id"]: o["status"] for o in ok(client.get("/orders", headers=ana))}
    assert history == {placed["id"]: "cancelled", preparing["id"]: "cancelled", order["id"]: "ready"}
    load_and_check(config.ORDERS_FILE.parent)
