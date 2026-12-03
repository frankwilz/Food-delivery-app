from app.core.errors import ConflictError, NotFoundError
from app.repositories.order_repository import OrderRepository
from app.schemas.order import CANCELLED, DELIVERED, OUT_FOR_DELIVERY, PLACED, PREPARING, READY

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
    """Reading orders. Orders are created only by `CheckoutService.checkout`."""

    def __init__(self, order_repository: OrderRepository):
        self.order_repository = order_repository

    def list_for_customer(self, customer_id: int) -> list[dict]:
        """The customer's orders, newest first."""
        orders = self.order_repository.get_by_customer(customer_id)
        # created_at is an ISO-8601 UTC string, so it sorts by time; the id breaks ties
        return sorted(orders, key=lambda order: (order["created_at"], order["id"]), reverse=True)

    def get_for_customer(self, customer_id: int, order_id: int) -> dict:
        """One of the customer's orders. Another customer's order is reported as not found,
        so the response does not reveal which order ids exist."""
        order = self.order_repository.get_by_id(order_id)
        if order is None or order["customer_id"] != customer_id:
            raise OrderNotFoundError(order_id)
        return order
