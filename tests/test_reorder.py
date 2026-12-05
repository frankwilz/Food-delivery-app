"""Tests for "order again": POST /orders/{order_id}/reorder."""

import pytest

from app.core.security import create_access_token
from app.schemas.cart import MAX_QUANTITY

ANA_ID, BEN_ID, CHLOE_DEACTIVATED_ID, MANAGER_ID = 1, 2, 3, 4
BOSTON_PIZZA, TACO_BELL = 1, 2
PEPPERONI, CAESAR, CRUNCHWRAP = 1, 2, 4  # Pepperoni and Caesar are Boston Pizza's, Crunchwrap is Taco Bell's


def auth(account_id: int) -> dict:
    return {"Authorization": f"Bearer {create_access_token(account_id)}"}


ANA, BEN, CHLOE, MANAGER = (auth(i) for i in (ANA_ID, BEN_ID, CHLOE_DEACTIVATED_ID, MANAGER_ID))


def place_order(client, headers, lines: dict[int, int]) -> dict:
    """Check out a real order with these {menu_item_id: quantity} lines."""
    for menu_item_id, quantity in lines.items():
        added = client.post("/cart/items", json={"menu_item_id": menu_item_id, "quantity": quantity}, headers=headers)
        assert added.status_code == 200, added.json()
    checkout = client.post("/checkout", headers=headers)
    assert checkout.status_code == 201, checkout.json()
    return checkout.json()


def cart_lines(cart: dict) -> list[tuple[int, int]]:
    return [(line["menu_item_id"], line["quantity"]) for line in cart["items"]]


@pytest.fixture
def order(client):
    """Ana's past Boston Pizza order: 2 Pepperoni and 1 Caesar. Her cart is empty afterwards."""
    return place_order(client, ANA, {PEPPERONI: 2, CAESAR: 1})


def test_reorder_puts_the_same_items_back_in_the_cart(client, order):
    response = client.post(f"/orders/{order['id']}/reorder", headers=ANA)

    assert response.status_code == 200
    body = response.json()
    assert cart_lines(body["cart"]) == [(PEPPERONI, 2), (CAESAR, 1)]
    assert body["cart"]["restaurant_id"] == BOSTON_PIZZA
    assert body["cart"] == client.get("/cart", headers=ANA).json()
    assert [(line["menu_item_id"], line["name"], line["quantity"]) for line in body["added"]] == [
        (PEPPERONI, "Pepperoni Pizza", 2),
        (CAESAR, "Caesar Salad", 1),
    ]
    assert body["skipped"] == []


def test_the_past_order_is_never_changed(client, order, tmp_path):
    before = (tmp_path / "orders.json").read_bytes()

    client.post(f"/orders/{order['id']}/reorder", headers=ANA)

    assert (tmp_path / "orders.json").read_bytes() == before
    assert client.get(f"/orders/{order['id']}", headers=ANA).json() == order


def test_the_cart_uses_todays_prices_not_the_old_ones(client, manager_client, order):
    manager_client.patch(f"/restaurants/{BOSTON_PIZZA}/menu/{PEPPERONI}", json={"price": 20.00})

    cart = client.post(f"/orders/{order['id']}/reorder", headers=ANA).json()["cart"]

    assert cart["items"][0]["unit_price"] == 20.00
    assert cart["total"] == round(2 * 20.00 + 9.49, 2)
    # The order keeps the price it was placed at
    assert client.get(f"/orders/{order['id']}", headers=ANA).json()["items"][0]["unit_price"] == 16.99


def test_items_that_can_no_longer_be_ordered_are_skipped_with_a_reason(client, manager_client, order):
    manager_client.patch(f"/restaurants/{BOSTON_PIZZA}/menu/{CAESAR}", json={"is_available": False})

    body = client.post(f"/orders/{order['id']}/reorder", headers=ANA).json()

    assert cart_lines(body["cart"]) == [(PEPPERONI, 2)]
    [skipped] = body["skipped"]
    assert (skipped["menu_item_id"], skipped["name"], skipped["quantity"]) == (CAESAR, "Caesar Salad", 1)
    assert "unavailable" in skipped["reason"].lower()


def test_a_removed_menu_item_is_skipped(client, manager_client, order):
    assert manager_client.delete(f"/restaurants/{BOSTON_PIZZA}/menu/{PEPPERONI}").status_code in (200, 204)

    body = client.post(f"/orders/{order['id']}/reorder", headers=ANA).json()

    assert cart_lines(body["cart"]) == [(CAESAR, 1)]
    assert [line["menu_item_id"] for line in body["skipped"]] == [PEPPERONI]


def test_nothing_orderable_is_409_and_the_cart_is_unchanged(client, manager_client, order, tmp_path):
    for item in (PEPPERONI, CAESAR):
        manager_client.patch(f"/restaurants/{BOSTON_PIZZA}/menu/{item}", json={"is_available": False})
    client.get("/cart", headers=ANA)  # creates the empty cart first, so only the reorder is compared
    before = (tmp_path / "carts.json").read_bytes()

    response = client.post(f"/orders/{order['id']}/reorder", headers=ANA)

    assert response.status_code == 409
    assert "nothing was added" in response.json()["detail"]
    assert (tmp_path / "carts.json").read_bytes() == before


def test_a_closed_restaurant_is_409(client, manager_client, order, tmp_path):
    manager_client.patch(f"/restaurants/{BOSTON_PIZZA}", json={"is_open": False})
    before = (tmp_path / "carts.json").read_bytes()

    response = client.post(f"/orders/{order['id']}/reorder", headers=ANA)

    assert response.status_code == 409
    assert "closed" in response.json()["detail"]
    assert (tmp_path / "carts.json").read_bytes() == before


def test_a_cart_with_another_restaurants_items_is_409_and_unchanged(client, order, tmp_path):
    client.post("/cart/items", json={"menu_item_id": CRUNCHWRAP, "quantity": 1}, headers=ANA)
    before = (tmp_path / "carts.json").read_bytes()

    response = client.post(f"/orders/{order['id']}/reorder", headers=ANA)

    assert response.status_code == 409
    assert "Clear the cart" in response.json()["detail"]
    assert (tmp_path / "carts.json").read_bytes() == before


def test_items_already_in_the_cart_get_the_quantities_added(client, order):
    client.post("/cart/items", json={"menu_item_id": PEPPERONI, "quantity": 1}, headers=ANA)

    cart = client.post(f"/orders/{order['id']}/reorder", headers=ANA).json()["cart"]

    assert cart_lines(cart) == [(PEPPERONI, 3), (CAESAR, 1)]


def test_a_quantity_above_the_limit_is_400_and_nothing_is_added(client, tmp_path):
    big = place_order(client, ANA, {PEPPERONI: MAX_QUANTITY, CAESAR: 1})
    client.post("/cart/items", json={"menu_item_id": PEPPERONI, "quantity": 1}, headers=ANA)
    before = (tmp_path / "carts.json").read_bytes()

    response = client.post(f"/orders/{big['id']}/reorder", headers=ANA)

    assert response.status_code == 400
    assert (tmp_path / "carts.json").read_bytes() == before
    assert cart_lines(client.get("/cart", headers=ANA).json()) == [(PEPPERONI, 1)]


def test_a_cancelled_order_can_be_ordered_again(client, order):
    assert client.post(f"/orders/{order['id']}/cancel", headers=ANA).status_code == 200

    response = client.post(f"/orders/{order['id']}/reorder", headers=ANA)

    assert response.status_code == 200
    assert cart_lines(response.json()["cart"]) == [(PEPPERONI, 2), (CAESAR, 1)]


def test_reorder_then_checkout_makes_a_new_order(client, manager_client, order):
    manager_client.patch(f"/restaurants/{BOSTON_PIZZA}/menu/{PEPPERONI}", json={"price": 20.00})
    client.post(f"/orders/{order['id']}/reorder", headers=ANA)

    again = client.post("/checkout", headers=ANA)

    assert again.status_code == 201
    new = again.json()
    assert new["id"] != order["id"] and new["status"] == "placed"
    assert [(line["menu_item_id"], line["quantity"], line["unit_price"]) for line in new["items"]] == [
        (PEPPERONI, 2, 20.00),
        (CAESAR, 1, 9.49),
    ]
    assert [o["id"] for o in client.get("/orders", headers=ANA).json()] == [new["id"], order["id"]]


def test_another_customers_order_is_404_and_nothing_is_written(client, order, tmp_path):
    before = {name: (tmp_path / name).read_bytes() for name in ("carts.json", "orders.json")}

    for headers in (BEN, MANAGER):
        response = client.post(f"/orders/{order['id']}/reorder", headers=headers)
        assert response.status_code == 404
        assert response.json() == {"detail": f"Order {order['id']} not found"}
    assert client.post("/orders/999/reorder", headers=ANA).status_code == 404
    assert {name: (tmp_path / name).read_bytes() for name in before} == before


def test_reorder_needs_an_active_signed_in_account(client, order):
    assert client.post(f"/orders/{order['id']}/reorder").status_code == 401
    assert client.post(f"/orders/{order['id']}/reorder", headers=CHLOE).status_code == 403


def test_openapi_documents_the_reorder_route(client):
    operation = client.get("/openapi.json").json()["paths"]["/orders/{order_id}/reorder"]["post"]

    assert operation["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].endswith("/ReorderResponse")
    assert {"400", "401", "403", "404", "409"} <= set(operation["responses"])
