"""Turning order and delivery events into notifications: who gets one, and what it says.

Services call one method per event, after their status change has been saved (outside their
`transaction(...)`), so a refused or failed change never notifies anyone. Sending is best-effort:
if a notification cannot be built or saved, the error is logged and the status change still
succeeds. The order or delivery itself stays the source of truth.

Services that are built without a notifier get `NullNotifier`, which does nothing.
"""

import logging
from datetime import datetime, timezone

from app.repositories.customer_repository import CustomerRepository
from app.repositories.notification_repository import NotificationRepository
from app.schemas.customer import MANAGER
from app.schemas.delivery import CANCELLED as DELIVERY_CANCELLED_STATUS
from app.schemas.delivery import PICKED_UP
from app.schemas.notification import (
    DELIVERY_ASSIGNED,
    DELIVERY_CANCELLED,
    DELIVERY_REASSIGNED,
    DRIVER_ASSIGNED,
    NEW_ORDER,
    ORDER_CANCELLED,
    ORDER_CANCELLED_BY_CUSTOMER,
    ORDER_DELIVERED,
    ORDER_OUT_FOR_DELIVERY,
    ORDER_PLACED,
    ORDER_PREPARING,
    ORDER_READY,
)
from app.schemas.order import DELIVERED, PREPARING, READY

logger = logging.getLogger(__name__)

# The customer's notification for each order status a manager sets
ORDER_STATUS_EVENTS = {
    PREPARING: (ORDER_PREPARING, "The restaurant is preparing your order #{order}."),
    READY: (ORDER_READY, "Your order #{order} is ready and waiting for a driver."),
}

# The customer's notification for each delivery move that moves the order on
DELIVERY_STATUS_EVENTS = {
    PICKED_UP: (ORDER_OUT_FOR_DELIVERY, "Your order #{order} is on its way."),
    DELIVERED: (ORDER_DELIVERED, "Your order #{order} has been delivered. Enjoy!"),
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class NullNotifier:
    """Sends nothing. The default for services built without a notifier (e.g. in unit tests)."""

    def order_placed(self, order: dict) -> None:
        pass

    def order_status_changed(self, order: dict) -> None:
        pass

    def order_cancelled(self, order: dict, by_role: str) -> None:
        pass

    def driver_assigned(self, delivery: dict, order: dict, previous_driver_id: int | None) -> None:
        pass

    def delivery_status_changed(self, delivery: dict, order: dict) -> None:
        pass


class Notifier(NullNotifier):
    """Creates the notifications of each event, all in one save. See the table in the README."""

    def __init__(self, notification_repository: NotificationRepository, customer_repository: CustomerRepository):
        self.notification_repository = notification_repository
        self.customer_repository = customer_repository

    # --- Events ---

    def order_placed(self, order: dict) -> None:
        self._send(lambda: [
            self._record(order["customer_id"], ORDER_PLACED, f"Your order #{order['id']} has been placed.", order),
            *self._to_managers(NEW_ORDER, f"New order #{order['id']} is waiting in the order queue.", order),
        ])

    def order_status_changed(self, order: dict) -> None:
        """A manager moved the order to `preparing` or `ready`."""
        event = ORDER_STATUS_EVENTS.get(order["status"])
        if event is None:
            return
        type_, message = event
        self._send(lambda: [self._record(order["customer_id"], type_, message.format(order=order["id"]), order)])

    def order_cancelled(self, order: dict, by_role: str) -> None:
        if by_role == MANAGER:
            self._send(lambda: [self._record(
                order["customer_id"], ORDER_CANCELLED, f"Your order #{order['id']} was cancelled by the restaurant.", order
            )])
            return
        self._send(lambda: [
            self._record(order["customer_id"], ORDER_CANCELLED, f"Your order #{order['id']} was cancelled.", order),
            *self._to_managers(
                ORDER_CANCELLED_BY_CUSTOMER, f"Order #{order['id']} was cancelled by the customer.", order
            ),
        ])

    def driver_assigned(self, delivery: dict, order: dict, previous_driver_id: int | None) -> None:
        """The delivery now has `delivery["driver_id"]`, which was `previous_driver_id` before."""
        driver_id = delivery["driver_id"]
        if driver_id is None or driver_id == previous_driver_id:
            return

        def records():
            driver = self.customer_repository.get_by_id(driver_id)
            name = driver["name"] if driver else "A driver"
            about = f"delivery #{delivery['id']} for order #{order['id']}"
            created = [
                self._record(order["customer_id"], DRIVER_ASSIGNED,
                             f"{name} will deliver your order #{order['id']}.", order, delivery),
                self._record(driver_id, DELIVERY_ASSIGNED, f"New {about}.", order, delivery),
            ]
            if previous_driver_id is not None:
                created.append(self._record(
                    previous_driver_id, DELIVERY_REASSIGNED,
                    f"Delivery #{delivery['id']} for order #{order['id']} was reassigned to another driver.",
                    order, delivery,
                ))
            return created

        self._send(records)

    def delivery_status_changed(self, delivery: dict, order: dict) -> None:
        """The delivery moved to `delivery["status"]` (picked up, delivered or cancelled)."""
        status = delivery["status"]
        if status in DELIVERY_STATUS_EVENTS:
            type_, message = DELIVERY_STATUS_EVENTS[status]
            self._send(lambda: [
                self._record(order["customer_id"], type_, message.format(order=order["id"]), order, delivery)
            ])
        elif status == DELIVERY_CANCELLED_STATUS and delivery["driver_id"] is not None:
            self._send(lambda: [self._record(
                delivery["driver_id"], DELIVERY_CANCELLED,
                f"Delivery #{delivery['id']} for order #{order['id']} was cancelled.", order, delivery,
            )])

    # --- Helpers ---

    def _send(self, build) -> None:
        # Best-effort: the status change this reports has already been saved, so a storage error here
        # is logged rather than turning that successful request into a 500
        try:
            self.notification_repository.create_many(build())
        except Exception:  # noqa: BLE001 - whatever went wrong, the saved status change must not become a 500
            logger.exception("Could not save notifications")

    def _to_managers(self, type_: str, message: str, order: dict) -> list[dict]:
        # Managers are not linked to restaurants, so every active manager hears about every order. A manager
        # who placed the order already gets the customer's notification, so is not told twice.
        return [
            self._record(account["id"], type_, message, order)
            for account in self.customer_repository.get_all()
            if account["role"] == MANAGER and account["is_active"] and account["id"] != order["customer_id"]
        ]

    @staticmethod
    def _record(recipient_id: int, type_: str, message: str, order: dict, delivery: dict | None = None) -> dict:
        return {
            "recipient_id": recipient_id,
            "type": type_,
            "message": message,
            "order_id": order["id"],
            "delivery_id": delivery["id"] if delivery else None,
            "created_at": now(),
            "is_read": False,
        }
