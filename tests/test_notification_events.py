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
