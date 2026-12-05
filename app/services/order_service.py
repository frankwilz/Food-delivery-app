from datetime import datetime, timezone

from app.core.errors import ConflictError, NotFoundError
from app.repositories.json_repository import transaction
from app.repositories.order_repository import OrderRepository
from app.schemas.customer import MANAGER
from app.schemas.order import (
    CANCELLED,
    DELIVERED,
    MANAGER_SET_STATUSES,
    OUT_FOR_DELIVERY,
    PLACED,
    PREPARING,
    READY,
)
from app.services.notifier import NullNotifier

# The one table of allowed status changes: each status maps to the statuses it may move to next.
# Every status change goes through `check_transition`, so no other code decides what is allowed.
# Who may make a move (manager, customer, the delivery workflow) is checked by the caller.
ORDER_TRANSITIONS: dict[str, tuple[str, ...]] = {
    PLACED: (PREPARING, CANCELLED),
    PREPARING: (READY, CANCELLED),
    READY: (OUT_FOR_DELIVERY,),
    OUT_FOR_DELIVERY: (DELIVERED,),
    DELIVERED: (),
    CANCELLED: (),
}

# Statuses an order never leaves
FINAL_STATUSES = frozenset(status for status, following in ORDER_TRANSITIONS.items() if not following)


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def newest_first(orders: list[dict]) -> list[dict]:
    # created_at is an ISO-8601 UTC string, so it sorts by time; the id breaks ties
    return sorted(orders, key=lambda order: (order["created_at"], order["id"]), reverse=True)


class OrderNotFoundError(NotFoundError):
    def __init__(self, order_id: int):
        super().__init__(f"Order {order_id} not found")


class InvalidStatusTransitionError(ConflictError):
    def __init__(self, current: str, new: str):
        allowed = ORDER_TRANSITIONS.get(current, ())
        hint = f"allowed next: {', '.join(allowed)}" if allowed else f"'{current}' is a final status"
        super().__init__(f"An order cannot move from '{current}' to '{new}' ({hint})")
        self.current = current
        self.new = new


class NotAManagerStatusError(ConflictError):
    def __init__(self, status: str):
        super().__init__(
            f"'{status}' is not set through a status change: a manager sets {' or '.join(MANAGER_SET_STATUSES)}; "
            f"cancel with POST /orders/{{id}}/cancel, and the delivery workflow sets the rest"
        )


class CustomerCannotCancelError(ConflictError):
    def __init__(self, order: dict):
        super().__init__(
            f"Order {order['id']} is '{order['status']}'; a customer can only cancel an order that is still "
            f"'{PLACED}'. Contact the restaurant to cancel it."
        )


def allowed_next_statuses(status: str) -> tuple[str, ...]:
    """The statuses an order in `status` may move to, in lifecycle order."""
    if status not in ORDER_TRANSITIONS:
        raise ValueError(f"Unknown order status: {status!r}")
    return ORDER_TRANSITIONS[status]


def check_transition(current: str, new: str) -> None:
    """Raise `InvalidStatusTransitionError` (409) unless the table allows moving from `current` to `new`.
    Staying in the same status is not a move, so it is refused too."""
    if new not in allowed_next_statuses(current):
        raise InvalidStatusTransitionError(current, new)


class OrderService:
    """Reading orders and changing their status. Orders are created only by `CheckoutService.checkout`.

    A status change writes only `status` and `updated_at` (`OrderRepository.update_status`); the
    checkout snapshot is never rewritten. Every change goes through `check_transition`.
    """

    def __init__(self, order_repository: OrderRepository, notifier: NullNotifier | None = None):
        self.order_repository = order_repository
        self.notifier = notifier or NullNotifier()

    def list_for_customer(self, customer_id: int) -> list[dict]:
        """The customer's orders, newest first."""
        return newest_first(self.order_repository.get_by_customer(customer_id))

    def list_all(self, status: str | None = None) -> list[dict]:
        """Every customer's orders, newest first, optionally only those in one status (6.4, manager)."""
        orders = self.order_repository.get_all()
        if status is not None:
            orders = [order for order in orders if order["status"] == status]
        return newest_first(orders)

    def get_for_account(self, account: dict, order_id: int) -> dict:
        """A manager can read any order (6.4); everyone else only their own (404 otherwise)."""
        if account["role"] == MANAGER:
            return self.get(order_id)
        return self.get_for_customer(account["id"], order_id)

    def get_for_customer(self, customer_id: int, order_id: int) -> dict:
        """One of the customer's orders. Another customer's order is reported as not found,
        so the response does not reveal which order ids exist."""
        order = self.order_repository.get_by_id(order_id)
        if order is None or order["customer_id"] != customer_id:
            raise OrderNotFoundError(order_id)
        return order

    def get(self, order_id: int) -> dict:
        order = self.order_repository.get_by_id(order_id)
        if order is None:
            raise OrderNotFoundError(order_id)
        return order

    def change_status(self, order_id: int, new_status: str) -> dict:
        """Move an order to `preparing` or `ready` (6.2, manager). 404 if it does not exist,
        409 for any move the transition table does not allow."""
        if new_status not in MANAGER_SET_STATUSES:
            raise NotAManagerStatusError(new_status)
        # The lock covers the check and the write, so two managers cannot both move the same order
        with transaction(self.order_repository):
            order = self.get(order_id)
            check_transition(order["status"], new_status)
            order = self.order_repository.update_status(order_id, new_status, now())
        # Only a saved change notifies, after the lock is released (see app/services/notifier.py)
        self.notifier.order_status_changed(order)
        return order

    def cancel(self, account: dict, order_id: int) -> dict:
        """Cancel an order (6.3). A customer can cancel their own order while it is `placed`; a manager
        can cancel any order the transition table allows (`placed` or `preparing`). The cancelled
        order stays in orders.json with its snapshot, so it can still be retrieved."""
        with transaction(self.order_repository):
            order = self.get_for_account(account, order_id)
            if account["role"] != MANAGER and order["status"] != PLACED:
                raise CustomerCannotCancelError(order)
            check_transition(order["status"], CANCELLED)
            order = self.order_repository.update_status(order_id, CANCELLED, now())
        self.notifier.order_cancelled(order, by_role=account["role"])
        return order
