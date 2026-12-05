"""Each status change creates the right notifications, through the real API; a refused one creates none.

Who gets what is the table in README "Notifications". Accounts from data/customers.json:
Ana (1) and Ben (2) are customers, Chloe (3) is deactivated, Dev (4) the manager, Eli (5) the driver.
"""

import json
import logging

import pytest

from app.core import config
from app.core.security import create_access_token
from app.repositories.notification_repository import NotificationRepository

ANA, BEN, MANAGER, DRIVER = 1, 2, 4, 5


def auth(account_id: int) -> dict:
    return {"Authorization": f"Bearer {create_access_token(account_id)}"}


def stored() -> list[dict]:
    return NotificationRepository(config.NOTIFICATIONS_FILE).get_all()


def sent_since(before: int) -> list[tuple]:
    """(recipient, type, order_id, delivery_id) of the notifications created after the first `before`."""
    return [(n["recipient_id"], n["type"], n["order_id"], n["delivery_id"]) for n in stored()[before:]]


def place_order(client, customer=BEN) -> int:
    added = client.post("/cart/items", headers=auth(customer), json={"menu_item_id": 1, "quantity": 2})
    assert added.status_code == 200, added.json()
    order = client.post("/checkout", headers=auth(customer))
    assert order.status_code == 201, order.json()
    return order.json()["id"]


def move(client, order_id: int, status: str):
    response = client.patch(f"/orders/{order_id}/status", headers=auth(MANAGER), json={"status": status})
    assert response.status_code == 200, response.json()


# --- Orders ---


def test_checkout_notifies_the_customer_and_the_manager(client):
    order_id = place_order(client)
    assert sent_since(0) == [(BEN, "order_placed", order_id, None), (MANAGER, "new_order", order_id, None)]
    messages = {n["type"]: n["message"] for n in stored()}
    assert messages["order_placed"] == f"Your order #{order_id} has been placed."
    # Stored in the same UTC ISO-8601 format as the order's own timestamp
    order = json.loads(config.ORDERS_FILE.read_text(encoding="utf-8"))[0]
    assert order["created_at"].endswith("+00:00") and stored()[0]["created_at"].endswith("+00:00")
    assert stored()[0]["created_at"] >= order["created_at"]


def test_favourites_and_reorder_keep_notifications_tied_to_the_new_checkout(client):
    original_id = place_order(client)
    original = client.get(f"/orders/{original_id}", headers=auth(BEN)).json()
    before = len(stored())
    assert client.put("/customers/me/favourites/1", headers=auth(BEN)).status_code == 200
    reordered = client.post(f"/orders/{original_id}/reorder", headers=auth(BEN))
    assert reordered.status_code == 200, reordered.json()
    assert sent_since(before) == []  # Saving and rebuilding the cart do not place an order.
    checkout = client.post("/checkout", headers=auth(BEN))
    assert checkout.status_code == 201, checkout.json()
    new_id = checkout.json()["id"]
    assert new_id != original_id
    assert sent_since(before) == [(BEN, "order_placed", new_id, None), (MANAGER, "new_order", new_id, None)]
    assert client.get(f"/orders/{original_id}", headers=auth(BEN)).json() == original
    assert [restaurant["id"] for restaurant in client.get("/customers/me/favourites", headers=auth(BEN)).json()] == [1]


@pytest.mark.parametrize("status", ["preparing", "ready"])
def test_kitchen_status_changes_notify_the_customer(client, status):
    order_id = place_order(client)
    if status == "ready":
        move(client, order_id, "preparing")
    before = len(stored())
    move(client, order_id, status)
    assert sent_since(before) == [(BEN, f"order_{status}", order_id, None)]


def test_customer_cancel_notifies_the_customer_and_the_manager(client):
    order_id = place_order(client)
    before = len(stored())
    assert client.post(f"/orders/{order_id}/cancel", headers=auth(BEN)).status_code == 200
    assert sent_since(before) == [
        (BEN, "order_cancelled", order_id, None),
        (MANAGER, "order_cancelled_by_customer", order_id, None),
    ]


def test_manager_cancel_notifies_only_the_customer(client):
    order_id = place_order(client)
    move(client, order_id, "preparing")
    before = len(stored())
    assert client.post(f"/orders/{order_id}/cancel", headers=auth(MANAGER)).status_code == 200
    assert sent_since(before) == [(BEN, "order_cancelled", order_id, None)]
    assert stored()[-1]["message"] == f"Your order #{order_id} was cancelled by the restaurant."


def test_deactivated_manager_is_not_notified(client):
    customers = json.loads(config.CUSTOMERS_FILE.read_text(encoding="utf-8"))
    customers.append({**customers[MANAGER - 1], "id": 6, "email": "old.manager@example.com", "is_active": False})
    config.CUSTOMERS_FILE.write_text(json.dumps(customers), encoding="utf-8")
    place_order(client)
    assert [n["recipient_id"] for n in stored() if n["type"] == "new_order"] == [MANAGER]


@pytest.mark.parametrize("refused", [
    "empty-cart checkout", "invalid move", "customer moves status", "unknown order",
    "customer cancels preparing", "driver cancels", "another customer's order",
])
def test_refused_order_changes_create_no_notification(client, refused):
    order_id = place_order(client)
    move(client, order_id, "preparing")
    before = config.NOTIFICATIONS_FILE.read_bytes()
    response = {
        "empty-cart checkout": lambda: client.post("/checkout", headers=auth(BEN)),
        "invalid move": lambda: client.patch(f"/orders/{order_id}/status", headers=auth(MANAGER),
                                             json={"status": "preparing"}),
        "customer moves status": lambda: client.patch(f"/orders/{order_id}/status", headers=auth(BEN),
                                                      json={"status": "ready"}),
        "unknown order": lambda: client.patch("/orders/999/status", headers=auth(MANAGER), json={"status": "ready"}),
        "customer cancels preparing": lambda: client.post(f"/orders/{order_id}/cancel", headers=auth(BEN)),
        "driver cancels": lambda: client.post(f"/orders/{order_id}/cancel", headers=auth(DRIVER)),
        "another customer's order": lambda: client.post(f"/orders/{order_id}/cancel", headers=auth(ANA)),
    }[refused]()
    assert response.status_code in (400, 403, 404, 409), response.json()
    assert config.NOTIFICATIONS_FILE.read_bytes() == before


def test_notification_storage_error_does_not_fail_the_status_change(client, monkeypatch, caplog):
    order_id = place_order(client)
    before = config.NOTIFICATIONS_FILE.read_bytes()

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(NotificationRepository, "save", fail)
    with caplog.at_level(logging.ERROR, logger="app.services.notifier"):
        response = client.patch(f"/orders/{order_id}/status", headers=auth(MANAGER), json={"status": "preparing"})
    assert response.status_code == 200
    assert client.get(f"/orders/{order_id}", headers=auth(BEN)).json()["status"] == "preparing"
    assert "Could not save notifications" in caplog.text
    assert config.NOTIFICATIONS_FILE.read_bytes() == before


def test_the_customer_reads_their_notifications_through_the_api(client):
    order_id = place_order(client)
    move(client, order_id, "preparing")
    body = client.get("/notifications", headers=auth(BEN)).json()
    assert [n["type"] for n in body] == ["order_preparing", "order_placed"]
    assert client.get("/notifications/unread-count", headers=auth(MANAGER)).json() == {"unread": 1}


def test_checkout_that_recovers_a_saved_order_notifies_for_it_once(client, monkeypatch):
    from app.services.cart_service import CartService

    added = client.post("/cart/items", headers=auth(BEN), json={"menu_item_id": 1, "quantity": 1})
    assert added.status_code == 200
    original = CartService.mark_checked_out
    calls = []

    def fail_once(self, cart_id):
        calls.append(cart_id)
        if len(calls) == 1:
            raise OSError("disk full")
        return original(self, cart_id)

    monkeypatch.setattr(CartService, "mark_checked_out", fail_once)
    # The order is saved but the cart is not closed: 500, and nobody has been told yet
    assert client.post("/checkout", headers=auth(BEN)).status_code == 500
    assert stored() == []
    # The retry finishes the job (409, the order already exists) and sends the order's notifications once
    retry = client.post("/checkout", headers=auth(BEN))
    assert retry.status_code == 409
    order_id = json.loads(config.ORDERS_FILE.read_text(encoding="utf-8"))[0]["id"]
    assert sent_since(0) == [(BEN, "order_placed", order_id, None), (MANAGER, "new_order", order_id, None)]
    # The cart is closed now, so nothing can be sent again
    assert client.post("/checkout", headers=auth(BEN)).status_code == 400
    assert len(stored()) == 2


# --- Deliveries ---

SECOND_DRIVER = 6


def ready_order(client) -> int:
    order_id = place_order(client)
    move(client, order_id, "preparing")
    move(client, order_id, "ready")
    return order_id


def create_delivery(client, order_id: int, driver_id: int | None = DRIVER) -> int:
    body = {"driver_id": driver_id} if driver_id is not None else {}
    response = client.post(f"/orders/{order_id}/delivery", headers=auth(MANAGER), json=body)
    assert response.status_code == 201, response.json()
    return response.json()["id"]


def delivery_status(client, delivery_id: int, status: str, account: int = DRIVER):
    response = client.patch(f"/deliveries/{delivery_id}/status", headers=auth(account), json={"status": status})
    assert response.status_code == 200, response.json()


def add_second_driver():
    customers = json.loads(config.CUSTOMERS_FILE.read_text(encoding="utf-8"))
    customers.append({**customers[DRIVER - 1], "id": SECOND_DRIVER, "name": "Fay Driver",
                      "email": "fay.driver@example.com"})
    config.CUSTOMERS_FILE.write_text(json.dumps(customers), encoding="utf-8")


def test_delivery_created_with_a_driver_notifies_the_customer_and_the_driver(client):
    order_id = ready_order(client)
    before = len(stored())
    delivery_id = create_delivery(client, order_id)
    assert sent_since(before) == [
        (BEN, "driver_assigned", order_id, delivery_id),
        (DRIVER, "delivery_assigned", order_id, delivery_id),
    ]
    assert stored()[before]["message"] == f"Eli Nguyen will deliver your order #{order_id}."


def test_delivery_created_without_a_driver_notifies_no_one(client):
    order_id = ready_order(client)
    before = len(stored())
    create_delivery(client, order_id, driver_id=None)
    assert sent_since(before) == []


def test_assigning_a_driver_to_a_pending_delivery(client):
    order_id = ready_order(client)
    delivery_id = create_delivery(client, order_id, driver_id=None)
    before = len(stored())
    response = client.patch(f"/deliveries/{delivery_id}/driver", headers=auth(MANAGER), json={"driver_id": DRIVER})
    assert response.status_code == 200, response.json()
    assert sent_since(before) == [
        (BEN, "driver_assigned", order_id, delivery_id),
        (DRIVER, "delivery_assigned", order_id, delivery_id),
    ]


def test_changing_the_driver_also_notifies_the_previous_driver(client):
    add_second_driver()
    order_id = ready_order(client)
    delivery_id = create_delivery(client, order_id)
    before = len(stored())
    response = client.patch(f"/deliveries/{delivery_id}/driver", headers=auth(MANAGER),
                            json={"driver_id": SECOND_DRIVER})
    assert response.status_code == 200, response.json()
    assert sent_since(before) == [
        (BEN, "driver_assigned", order_id, delivery_id),
        (SECOND_DRIVER, "delivery_assigned", order_id, delivery_id),
        (DRIVER, "delivery_reassigned", order_id, delivery_id),
    ]


def test_assigning_the_same_driver_again_notifies_no_one(client):
    order_id = ready_order(client)
    delivery_id = create_delivery(client, order_id)
    before = len(stored())
    response = client.patch(f"/deliveries/{delivery_id}/driver", headers=auth(MANAGER), json={"driver_id": DRIVER})
    assert response.status_code == 200
    assert sent_since(before) == []


def test_pickup_and_delivery_notify_the_customer(client):
    order_id = ready_order(client)
    delivery_id = create_delivery(client, order_id)
    before = len(stored())
    delivery_status(client, delivery_id, "picked_up")
    assert sent_since(before) == [(BEN, "order_out_for_delivery", order_id, delivery_id)]
    delivery_status(client, delivery_id, "delivered")
    assert sent_since(before + 1) == [(BEN, "order_delivered", order_id, delivery_id)]
    body = client.get("/notifications", headers=auth(BEN)).json()
    assert [n["type"] for n in body][:2] == ["order_delivered", "order_out_for_delivery"]


def test_cancelled_delivery_notifies_its_driver(client):
    order_id = ready_order(client)
    delivery_id = create_delivery(client, order_id)
    before = len(stored())
    delivery_status(client, delivery_id, "cancelled", account=MANAGER)
    assert sent_since(before) == [(DRIVER, "delivery_cancelled", order_id, delivery_id)]


def test_cancelled_pending_delivery_notifies_no_one(client):
    order_id = ready_order(client)
    delivery_id = create_delivery(client, order_id, driver_id=None)
    before = len(stored())
    delivery_status(client, delivery_id, "cancelled", account=MANAGER)
    assert sent_since(before) == []


@pytest.mark.parametrize("refused", [
    "order not ready", "second active delivery", "not a driver", "driver cancels", "customer moves",
    "skips pickup", "another driver's delivery", "unknown delivery", "driver change after pickup",
])
def test_refused_delivery_changes_create_no_notification(client, refused):
    add_second_driver()
    order_id = ready_order(client)
    delivery_id = create_delivery(client, order_id)
    placed_id = place_order(client, customer=ANA)
    if refused == "driver change after pickup":
        delivery_status(client, delivery_id, "picked_up")
    before = config.NOTIFICATIONS_FILE.read_bytes()
    status = lambda who, value: client.patch(f"/deliveries/{delivery_id}/status", headers=auth(who),
                                             json={"status": value})
    response = {
        "order not ready": lambda: client.post(f"/orders/{placed_id}/delivery", headers=auth(MANAGER), json={}),
        "second active delivery": lambda: client.post(f"/orders/{order_id}/delivery", headers=auth(MANAGER),
                                                      json={}),
        "not a driver": lambda: client.patch(f"/deliveries/{delivery_id}/driver", headers=auth(MANAGER),
                                             json={"driver_id": BEN}),
        "driver cancels": lambda: status(DRIVER, "cancelled"),
        "customer moves": lambda: status(BEN, "picked_up"),
        "skips pickup": lambda: status(DRIVER, "delivered"),
        "another driver's delivery": lambda: status(SECOND_DRIVER, "picked_up"),
        "unknown delivery": lambda: client.patch("/deliveries/999/status", headers=auth(MANAGER),
                                                 json={"status": "cancelled"}),
        "driver change after pickup": lambda: client.patch(f"/deliveries/{delivery_id}/driver",
                                                           headers=auth(MANAGER), json={"driver_id": SECOND_DRIVER}),
    }[refused]()
    assert response.status_code in (403, 404, 409), response.json()
    assert config.NOTIFICATIONS_FILE.read_bytes() == before


def test_delivery_save_error_rolls_back_and_notifies_no_one(client, monkeypatch):
    from app.repositories.delivery_repository import DeliveryRepository

    order_id = ready_order(client)
    delivery_id = create_delivery(client, order_id)
    before = config.NOTIFICATIONS_FILE.read_bytes()

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(DeliveryRepository, "save", fail)
    response = client.patch(f"/deliveries/{delivery_id}/status", headers=auth(DRIVER), json={"status": "picked_up"})
    assert response.status_code == 500
    assert config.NOTIFICATIONS_FILE.read_bytes() == before
