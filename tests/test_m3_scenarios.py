"""9.5 (#141): the five M3 scenarios through real authenticated API calls.

The autouse isolated_data fixture redirects all six JSON stores into tmp_path and
starts with no carts, orders or deliveries. These scenarios never write seed files,
mock services, or set order/delivery state directly.
"""

from decimal import Decimal

import pytest

from data_consistency import load_and_check


@pytest.fixture
def actors(client):
    accounts = {
        "customer": ("ana.souza@example.com", "Ana-demo-2026"),
        "manager": ("dev.patel@example.com", "Dev-demo-2026"),
        "driver": ("eli.nguyen@example.com", "Eli-demo-2026"),
    }
    headers = {}
    for role, (email, password) in accounts.items():
        login = client.post("/auth/login", json={"email": email, "password": password})
        assert login.status_code == 200, login.json()
        headers[role] = {"Authorization": "Bearer " + login.json()["access_token"]}
    return headers


def api(client, actors, method, path, role="customer", status=200, **kwargs):
    response = client.request(method, path, headers=actors[role], **kwargs)
    assert response.status_code == status, response.json()
    return response.json()


def add(client, actors, item=1, quantity=1):
    return api(client, actors, "POST", "/cart/items", json={"menu_item_id": item, "quantity": quantity})


def checkout(client, actors):
    return api(client, actors, "POST", "/checkout", status=201)


def stores(tmp_path):
    return {path.name: path.read_bytes() for path in tmp_path.glob("*.json")}


def rejected(client, actors, tmp_path, method, path, role="customer", **kwargs):
    before = stores(tmp_path)
    error = api(client, actors, method, path, role, status=409, **kwargs)
    assert isinstance(error["detail"], str)
    assert stores(tmp_path) == before


def snapshot(order):
    return {key: value for key, value in order.items() if key not in ("status", "updated_at")}


def test_scenario_1_standard_fulfillment_reaches_delivery_and_reports(client, actors, tmp_path):
    add(client, actors, quantity=2)
    cart = add(client, actors, item=2)
    order = checkout(client, actors)
    order_path = f"/orders/{order['id']}"
    assert order["status"] == "placed"
    assert order["total"] == cart["total"]
    assert api(client, actors, "GET", "/cart")["items"] == []
    load_and_check(tmp_path)

    # Kitchen processing must not count as delivered revenue.
    assert api(client, actors, "GET", "/reports/revenue-by-restaurant", "manager") == []
    for status in ("preparing", "ready"):
        moved = api(client, actors, "PATCH", order_path + "/status", "manager", json={"status": status})
        assert moved["status"] == status
        assert snapshot(moved) == snapshot(order)
        load_and_check(tmp_path)

    drivers = api(client, actors, "GET", "/drivers", "manager")
    driver = api(client, actors, "GET", "/customers/me", "driver")
    assert driver["id"] in [entry["id"] for entry in drivers]
    delivery = api(client, actors, "POST", order_path + "/delivery", "manager", status=201)
    assert delivery["status"] == "pending"
    assigned = api(client, actors, "PATCH", f"/deliveries/{delivery['id']}/driver", "manager",
                   json={"driver_id": driver["id"]})
    assert assigned["status"] == "assigned"
    mine = api(client, actors, "GET", "/deliveries/mine", "driver")
    assert [entry["id"] for entry in mine] == [delivery["id"]]
    assert mine[0]["delivery_address"] == order["delivery_address"]
    assert mine[0]["restaurant_id"] == order["restaurant_id"]
    load_and_check(tmp_path)

    for status, order_status in (("picked_up", "out_for_delivery"), ("delivered", "delivered")):
        moved = api(client, actors, "PATCH", f"/deliveries/{delivery['id']}/status", "driver", json={"status": status})
        saved = api(client, actors, "GET", order_path)
        assert (moved["status"], saved["status"]) == (status, order_status)
        assert moved["updated_at"] == saved["updated_at"]
        assert snapshot(saved) == snapshot(order)
        assert api(client, actors, "GET", order_path + "/delivery") == moved
        load_and_check(tmp_path)
        if status == "picked_up":
            assert api(client, actors, "GET", "/reports/revenue-by-restaurant", "manager") == []

    before_reports = stores(tmp_path)
    revenue = api(client, actors, "GET", "/reports/revenue-by-restaurant", "manager")
    assert len(revenue) == 1
    assert revenue[0]["restaurant_id"] == order["restaurant_id"]
    assert revenue[0]["delivered_orders"] == 1
    assert Decimal(revenue[0]["revenue"]) == Decimal(str(order["total"]))
    counts = api(client, actors, "GET", "/reports/orders-by-status", "manager")
    assert {row["status"]: row["count"] for row in counts}["delivered"] == 1
    assert sum(row["count"] for row in counts) == 1
    top = api(client, actors, "GET", "/reports/top-items", "manager")
    assert {row["menu_item_id"]: row["quantity"] for row in top} == {1: 2, 2: 1}
    assert stores(tmp_path) == before_reports


def test_scenario_2_item_unavailable_before_checkout_has_no_partial_order(client, actors, tmp_path):
    add(client, actors, quantity=2)
    add(client, actors, item=2)
    api(client, actors, "PATCH", "/restaurants/1/menu/1", "manager", json={"is_available": False})
    cart = api(client, actors, "GET", "/cart")
    assert next(line for line in cart["items"] if line["menu_item_id"] == 1)["is_orderable"] is False
    rejected(client, actors, tmp_path, "POST", "/checkout")
    assert api(client, actors, "GET", "/orders") == []
    assert api(client, actors, "GET", "/deliveries", "manager") == []
    assert api(client, actors, "GET", "/cart") == cart
    load_and_check(tmp_path)
    # A rejected checkout must remain usable once the item is available again.
    api(client, actors, "PATCH", "/restaurants/1/menu/1", "manager", json={"is_available": True})
    assert len(checkout(client, actors)["items"]) == 2
    load_and_check(tmp_path)


def test_scenario_3_checkout_uses_current_menu_price_and_preserves_it(client, actors, tmp_path):
    old_cart = add(client, actors, quantity=2)
    api(client, actors, "PATCH", "/restaurants/1/menu/1", "manager", json={"price": 18.50})
    assert old_cart["total"] != 37.00
    assert api(client, actors, "GET", "/cart")["total"] == 37.00
    order = checkout(client, actors)
    assert (order["items"][0]["unit_price"], order["items"][0]["line_total"], order["total"]) == (18.50, 37.00, 37.00)
    api(client, actors, "PATCH", "/restaurants/1/menu/1", "manager", json={"price": 20.00})
    assert api(client, actors, "GET", f"/orders/{order['id']}") == order
    load_and_check(tmp_path)


def test_scenario_4_address_change_only_affects_new_order_snapshots(client, actors, tmp_path):
    profile = api(client, actors, "GET", "/customers/me")
    add(client, actors)
    old = checkout(client, actors)
    # Change the address after filling the next cart, to prove checkout reads the current profile.
    add(client, actors)
    new_address = "95 Scenario Avenue, Kelowna"
    api(client, actors, "PATCH", "/customers/me", json={"delivery_address": new_address})
    new = checkout(client, actors)
    assert old["delivery_address"] == profile["delivery_address"] != new_address
    assert new["delivery_address"] == new_address
    assert api(client, actors, "GET", f"/orders/{old['id']}") == old
    assert api(client, actors, "GET", f"/orders/{new['id']}") == new
    assert {order["id"] for order in api(client, actors, "GET", "/orders")} == {old["id"], new["id"]}
    load_and_check(tmp_path)


def test_scenario_5_eligible_cancel_and_invalid_order_delivery_transitions(client, actors, tmp_path):
    add(client, actors)
    placed = checkout(client, actors)
    path = f"/orders/{placed['id']}"
    cancelled = api(client, actors, "POST", path + "/cancel")
    assert cancelled["status"] == "cancelled"
    assert snapshot(cancelled) == snapshot(placed)
    rejected(client, actors, tmp_path, "POST", path + "/cancel")
    rejected(client, actors, tmp_path, "POST", path + "/delivery", "manager")
    rejected(client, actors, tmp_path, "PATCH", path + "/status", "manager", json={"status": "preparing"})

    add(client, actors)
    preparing = checkout(client, actors)
    path = f"/orders/{preparing['id']}"
    api(client, actors, "PATCH", path + "/status", "manager", json={"status": "preparing"})
    rejected(client, actors, tmp_path, "POST", path + "/cancel")
    assert api(client, actors, "POST", path + "/cancel", "manager")["status"] == "cancelled"

    add(client, actors)
    ready = checkout(client, actors)
    path = f"/orders/{ready['id']}"
    rejected(client, actors, tmp_path, "PATCH", path + "/status", "manager", json={"status": "ready"})
    for status in ("preparing", "ready"):
        api(client, actors, "PATCH", path + "/status", "manager", json={"status": status})
    rejected(client, actors, tmp_path, "POST", path + "/cancel", "manager")
    delivery = api(client, actors, "POST", path + "/delivery", "manager", status=201, json={"driver_id": 5})
    delivery_path = f"/deliveries/{delivery['id']}/status"
    rejected(client, actors, tmp_path, "PATCH", delivery_path, "driver", json={"status": "delivered"})
    for status in ("picked_up", "delivered"):
        api(client, actors, "PATCH", delivery_path, "driver", json={"status": status})
    rejected(client, actors, tmp_path, "PATCH", delivery_path, "driver", json={"status": "picked_up"})
    assert api(client, actors, "GET", path)["status"] == "delivered"
    revenue = api(client, actors, "GET", "/reports/revenue-by-restaurant", "manager")
    assert revenue[0]["delivered_orders"] == 1
    assert Decimal(revenue[0]["revenue"]) == Decimal(str(ready["total"]))
    load_and_check(tmp_path)
