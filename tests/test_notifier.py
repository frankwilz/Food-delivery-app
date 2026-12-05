"""Notifier: which accounts each event notifies, and what the message says."""

import json
import logging

import pytest

from app.core import config
from app.repositories.customer_repository import CustomerRepository
from app.repositories.notification_repository import NotificationRepository
from app.schemas.notification import Notification
from app.services.notifier import NullNotifier, Notifier

CUSTOMER_ID, MANAGER_ID, DRIVER_ID = 2, 4, 5
ORDER = {"id": 12, "customer_id": CUSTOMER_ID, "status": "placed"}


@pytest.fixture
def notifier() -> Notifier:
    return Notifier(NotificationRepository(config.NOTIFICATIONS_FILE), CustomerRepository(config.CUSTOMERS_FILE))


def sent(notifier) -> list[tuple]:
    """(recipient, type, message, order_id, delivery_id) of every saved notification, in order."""
    records = notifier.notification_repository.get_all()
    for record in records:
        Notification.model_validate(record)
        assert record["is_read"] is False
    return [(r["recipient_id"], r["type"], r["message"], r["order_id"], r["delivery_id"]) for r in records]


def delivery(driver_id=DRIVER_ID, status="assigned"):
    return {"id": 3, "order_id": ORDER["id"], "driver_id": driver_id, "status": status}


def add_account(account_id, role, is_active=True, name="Extra"):
    customers = json.loads(config.CUSTOMERS_FILE.read_text(encoding="utf-8"))
    customers.append({**customers[0], "id": account_id, "role": role, "is_active": is_active, "name": name,
                      "email": f"extra{account_id}@example.com"})
    config.CUSTOMERS_FILE.write_text(json.dumps(customers), encoding="utf-8")


def test_order_placed_tells_the_customer_and_every_active_manager(notifier):
    add_account(6, "manager")
    add_account(7, "manager", is_active=False)
    notifier.order_placed(ORDER)
    assert sent(notifier) == [
        (CUSTOMER_ID, "order_placed", "Your order #12 has been placed.", 12, None),
        (MANAGER_ID, "new_order", "New order #12 is waiting in the order queue.", 12, None),
        (6, "new_order", "New order #12 is waiting in the order queue.", 12, None),
    ]


@pytest.mark.parametrize("status,type_,message", [
    ("preparing", "order_preparing", "The restaurant is preparing your order #12."),
    ("ready", "order_ready", "Your order #12 is ready and waiting for a driver."),
])
def test_manager_status_changes_tell_the_customer(notifier, status, type_, message):
    notifier.order_status_changed({**ORDER, "status": status})
    assert sent(notifier) == [(CUSTOMER_ID, type_, message, 12, None)]


def test_other_order_statuses_send_nothing(notifier):
    notifier.order_status_changed({**ORDER, "status": "placed"})
    assert sent(notifier) == []


def test_customer_cancel_tells_the_customer_and_managers(notifier):
    notifier.order_cancelled({**ORDER, "status": "cancelled"}, by_role="customer")
    assert sent(notifier) == [
        (CUSTOMER_ID, "order_cancelled", "Your order #12 was cancelled.", 12, None),
        (MANAGER_ID, "order_cancelled_by_customer", "Order #12 was cancelled by the customer.", 12, None),
    ]


def test_manager_cancel_tells_only_the_customer(notifier):
    notifier.order_cancelled({**ORDER, "status": "cancelled"}, by_role="manager")
    assert sent(notifier) == [
        (CUSTOMER_ID, "order_cancelled", "Your order #12 was cancelled by the restaurant.", 12, None),
    ]


def test_first_driver_tells_the_customer_and_the_driver(notifier):
    notifier.driver_assigned(delivery(), ORDER, previous_driver_id=None)
    assert sent(notifier) == [
        (CUSTOMER_ID, "driver_assigned", "Eli Nguyen will deliver your order #12.", 12, 3),
        (DRIVER_ID, "delivery_assigned", "New delivery #3 for order #12.", 12, 3),
    ]


def test_changing_driver_also_tells_the_previous_driver(notifier):
    add_account(6, "driver", name="Fay Driver")
    notifier.driver_assigned(delivery(driver_id=6), ORDER, previous_driver_id=DRIVER_ID)
    assert sent(notifier) == [
        (CUSTOMER_ID, "driver_assigned", "Fay Driver will deliver your order #12.", 12, 3),
        (6, "delivery_assigned", "New delivery #3 for order #12.", 12, 3),
        (DRIVER_ID, "delivery_reassigned", "Delivery #3 for order #12 was reassigned to another driver.", 12, 3),
    ]


@pytest.mark.parametrize("driver_id,previous", [(DRIVER_ID, DRIVER_ID), (None, None)])
def test_same_driver_or_no_driver_sends_nothing(notifier, driver_id, previous):
    notifier.driver_assigned(delivery(driver_id=driver_id), ORDER, previous_driver_id=previous)
    assert sent(notifier) == []


@pytest.mark.parametrize("status,type_,message", [
    ("picked_up", "order_out_for_delivery", "Your order #12 is on its way."),
    ("delivered", "order_delivered", "Your order #12 has been delivered. Enjoy!"),
])
def test_delivery_progress_tells_the_customer(notifier, status, type_, message):
    notifier.delivery_status_changed(delivery(status=status), ORDER)
    assert sent(notifier) == [(CUSTOMER_ID, type_, message, 12, 3)]


def test_cancelled_delivery_tells_its_driver(notifier):
    notifier.delivery_status_changed(delivery(status="cancelled"), ORDER)
    assert sent(notifier) == [(DRIVER_ID, "delivery_cancelled", "Delivery #3 for order #12 was cancelled.", 12, 3)]


def test_cancelled_delivery_without_a_driver_sends_nothing(notifier):
    notifier.delivery_status_changed(delivery(driver_id=None, status="cancelled"), ORDER)
    assert sent(notifier) == []


def test_storage_error_is_logged_not_raised(notifier, monkeypatch, caplog):
    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(NotificationRepository, "save", fail)
    with caplog.at_level(logging.ERROR, logger="app.services.notifier"):
        notifier.order_placed(ORDER)
    assert "Could not save notifications" in caplog.text
    assert json.loads(config.NOTIFICATIONS_FILE.read_text(encoding="utf-8")) == []


def test_null_notifier_does_nothing():
    quiet = NullNotifier()
    quiet.order_placed(ORDER)
    quiet.order_status_changed(ORDER)
    quiet.order_cancelled(ORDER, "customer")
    quiet.driver_assigned(delivery(), ORDER, None)
    quiet.delivery_status_changed(delivery(), ORDER)
    assert json.loads(config.NOTIFICATIONS_FILE.read_text(encoding="utf-8")) == []


def test_a_manager_who_orders_is_not_told_twice(notifier):
    notifier.order_placed({**ORDER, "customer_id": MANAGER_ID})
    assert sent(notifier) == [(MANAGER_ID, "order_placed", "Your order #12 has been placed.", 12, None)]


def test_any_error_while_building_is_logged_not_raised(notifier, monkeypatch, caplog):
    def broken(*args):
        raise KeyError("is_active")

    monkeypatch.setattr(CustomerRepository, "get_all", broken)
    with caplog.at_level(logging.ERROR, logger="app.services.notifier"):
        notifier.order_placed(ORDER)
    assert "Could not save notifications" in caplog.text
    assert sent(notifier) == []
