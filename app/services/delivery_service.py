import logging
from datetime import datetime, timezone

from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.repositories.customer_repository import CustomerRepository
from app.repositories.delivery_repository import DeliveryRepository
from app.repositories.json_repository import transaction
from app.repositories.order_repository import OrderRepository
from app.schemas.customer import DRIVER, MANAGER
from app.schemas.delivery import ASSIGNED, CANCELLED, DELIVERED, PENDING, PICKED_UP
from app.schemas.order import DELIVERED as ORDER_DELIVERED
from app.schemas.order import OUT_FOR_DELIVERY, READY
from app.services.notifier import NullNotifier
from app.services.order_service import OrderNotFoundError, check_transition, newest_first

logger = logging.getLogger(__name__)

# The one table of allowed delivery status changes, like ORDER_TRANSITIONS for orders. Each status
# maps to the statuses it may move to next. Assigning a driver moves pending → assigned; changing the
# driver of an assigned delivery is not a status move. Who may make each move is checked by the caller.
DELIVERY_TRANSITIONS: dict[str, tuple[str, ...]] = {
    PENDING: (ASSIGNED, CANCELLED),
    ASSIGNED: (PICKED_UP, CANCELLED),
    PICKED_UP: (DELIVERED,),
    DELIVERED: (),
    CANCELLED: (),
}

# Statuses in which the driver may still be set or changed: before the food has been picked up
DRIVER_CHANGEABLE_STATUSES = (PENDING, ASSIGNED)

# What a delivery move does to its order (7.3). Moves not listed leave the order as it is: while a
# delivery is pending, assigned or cancelled, its order stays `ready`.
ORDER_STATUS_FOR_DELIVERY: dict[str, str] = {
    PICKED_UP: OUT_FOR_DELIVERY,
    DELIVERED: ORDER_DELIVERED,
}

# Moves that only make sense with a driver on the delivery
NEEDS_DRIVER = (PICKED_UP, DELIVERED)


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class DeliveryNotFoundError(NotFoundError):
    def __init__(self, delivery_id: int):
        super().__init__(f"Delivery {delivery_id} not found")


class OrderNotReadyError(ConflictError):
    def __init__(self, order: dict):
        super().__init__(
            f"Order {order['id']} is '{order['status']}'; a delivery can only be created once it is '{READY}'"
        )


class ActiveDeliveryExistsError(ConflictError):
    def __init__(self, order_id: int, delivery: dict):
        super().__init__(
            f"Order {order_id} already has an active delivery ({delivery['id']}, '{delivery['status']}'). "
            f"Cancel it before creating another."
        )


class NoDeliveryForOrderError(NotFoundError):
    def __init__(self, order_id: int):
        super().__init__(f"Order {order_id} has no delivery yet")


class DriverNotFoundError(NotFoundError):
    def __init__(self, driver_id: int):
        super().__init__(f"Driver {driver_id} not found")


class NotAnActiveDriverError(ConflictError):
    def __init__(self, account: dict):
        reason = "is deactivated" if not account["is_active"] else f"is a {account['role']}, not a {DRIVER}"
        super().__init__(f"Account {account['id']} cannot be assigned: it {reason}")


class DriverCannotChangeError(ConflictError):
    def __init__(self, delivery: dict):
        super().__init__(
            f"Delivery {delivery['id']} is '{delivery['status']}'; the driver can only be set while it is "
            f"{' or '.join(DRIVER_CHANGEABLE_STATUSES)}"
        )


class InvalidDeliveryTransitionError(ConflictError):
    def __init__(self, current: str, new: str):
        allowed = DELIVERY_TRANSITIONS.get(current, ())
        hint = f"allowed next: {', '.join(allowed)}" if allowed else f"'{current}' is a final status"
        super().__init__(f"A delivery cannot move from '{current}' to '{new}' ({hint})")


class DeliveryHasNoDriverError(ConflictError):
    def __init__(self, delivery: dict, new: str):
        super().__init__(f"Delivery {delivery['id']} has no driver, so it cannot be marked '{new}'. Assign a driver first.")


class DeliveryStatusRoleError(ForbiddenError):
    def __init__(self, new: str):
        who = "a manager" if new == CANCELLED else "the assigned driver or a manager"
        super().__init__(f"Only {who} can mark a delivery '{new}'")


def check_delivery_transition(current: str, new: str) -> None:
    """Raise `InvalidDeliveryTransitionError` (409) unless the table allows moving from `current` to `new`."""
    if new not in DELIVERY_TRANSITIONS.get(current, ()):
        raise InvalidDeliveryTransitionError(current, new)


def check_incomplete_move(delivery: dict, order: dict, requested: str | None = None) -> None:
    """Only the original move may finish an order-first save interrupted before its delivery save."""
    recovery = {
        (ASSIGNED, OUT_FOR_DELIVERY): PICKED_UP,
        (PICKED_UP, ORDER_DELIVERED): DELIVERED,
    }.get((delivery["status"], order["status"]))
    if recovery is not None and requested != recovery:
        raise ConflictError(
            f"Delivery {delivery['id']} has an incomplete '{recovery}' update. "
            f"Retry that status update before cancelling or changing its driver."
        )


class DeliveryService:
    """Creating deliveries and assigning drivers (7.2), and moving them on to delivered (7.3).

    Every check runs before anything is written, under the deliveries and orders locks, so two
    managers cannot both create a delivery for the same order, and a failed request changes nothing.

    Keeping the order in step (7.3): picking up a delivery sets its order to `out_for_delivery`, and
    completing it sets the order to `delivered`. Both files change, so `update_status` validates both
    moves first, then saves the order first and delivery second. A delivery save error restores the
    original orders under both locks. A crash (or a failed rollback) can still leave the order ahead:
    only retrying that original move is then allowed; cancelling/reassigning cannot strand it.
    """

    def __init__(
        self,
        delivery_repository: DeliveryRepository,
        order_repository: OrderRepository,
        customer_repository: CustomerRepository,
        notifier: NullNotifier | None = None,
    ):
        self.delivery_repository = delivery_repository
        self.order_repository = order_repository
        self.customer_repository = customer_repository
        self.notifier = notifier or NullNotifier()

    def get(self, delivery_id: int) -> dict:
        delivery = self.delivery_repository.get_by_id(delivery_id)
        if delivery is None:
            raise DeliveryNotFoundError(delivery_id)
        return delivery

    def get_driver(self, driver_id: int) -> dict:
        """The account if it exists, is active and has the driver role: 404 if there is no such
        account, 409 if it is deactivated or not a driver."""
        account = self.customer_repository.get_by_id(driver_id)
        if account is None:
            raise DriverNotFoundError(driver_id)
        if account["role"] != DRIVER or not account["is_active"]:
            raise NotAnActiveDriverError(account)
        return account

    def create_for_order(self, order_id: int, driver_id: int | None = None) -> dict:
        """Create the delivery of a `ready` order, `pending` without a driver or `assigned` with one.

        404 if the order or driver does not exist; 409 if the order is not `ready`, already has an
        active delivery, or the driver is deactivated or not a driver.
        """
        with transaction(self.delivery_repository, self.order_repository):
            order = self.order_repository.get_by_id(order_id)
            if order is None:
                raise OrderNotFoundError(order_id)
            if order["status"] != READY:
                raise OrderNotReadyError(order)
            active = self.delivery_repository.get_active_for_order(order_id)
            if active is not None:
                raise ActiveDeliveryExistsError(order_id, active)
            if driver_id is not None:
                self.get_driver(driver_id)
            timestamp = now()
            delivery = self.delivery_repository.create(
                {
                    "order_id": order_id,
                    "driver_id": driver_id,
                    "status": PENDING if driver_id is None else ASSIGNED,
                    "created_at": timestamp,
                    "updated_at": timestamp,
                }
            )
        # Only after the save, outside the locks (see app/services/notifier.py). No driver: nobody to tell yet.
        self.notifier.driver_assigned(delivery, order, previous_driver_id=None)
        return delivery

    def assign_driver(self, delivery_id: int, driver_id: int) -> dict:
        """Set the driver of a `pending` delivery (it becomes `assigned`), or change the driver of an
        `assigned` one. Once the food is picked up the driver can no longer change (409)."""
        with transaction(self.delivery_repository, self.order_repository):
            delivery = self.get(delivery_id)
            if delivery["status"] not in DRIVER_CHANGEABLE_STATUSES:
                raise DriverCannotChangeError(delivery)
            order = self.order_repository.get_by_id(delivery["order_id"])
            if order is None:
                raise OrderNotFoundError(delivery["order_id"])
            check_incomplete_move(delivery, order)
            self.get_driver(driver_id)
            if delivery["status"] == PENDING:
                check_delivery_transition(PENDING, ASSIGNED)
            updated = self.delivery_repository.update(
                delivery_id, {"driver_id": driver_id, "status": ASSIGNED, "updated_at": now()}
            )
        # Tells the customer and the new driver, and the previous driver if there was a different one
        self.notifier.driver_assigned(updated, order, previous_driver_id=delivery["driver_id"])
        return updated

    def list_all(self, status: str | None = None) -> list[dict]:
        """Every delivery, newest first, optionally only those in one status (manager)."""
        deliveries = self.delivery_repository.get_all()
        if status is not None:
            deliveries = [delivery for delivery in deliveries if delivery["status"] == status]
        return newest_first(deliveries)

    def list_for_driver(self, driver_id: int) -> list[dict]:
        """The deliveries assigned to this driver, newest first, each with the restaurant to collect from
        and the address to deliver to (from the order's checkout snapshot)."""
        orders = {order["id"]: order for order in self.order_repository.get_all()}
        return [
            {
                **delivery,
                "restaurant_id": orders[delivery["order_id"]]["restaurant_id"],
                "delivery_address": orders[delivery["order_id"]]["delivery_address"],
            }
            for delivery in newest_first(self.delivery_repository.get_by_driver(driver_id))
            if delivery["order_id"] in orders
        ]

    def list_drivers(self) -> list[dict]:
        """The active drivers a manager can assign, by id."""
        return [
            {"id": account["id"], "name": account["name"]}
            for account in self.customer_repository.get_all()
            if account["role"] == DRIVER and account["is_active"]
        ]

    def get_for_order(self, account: dict, order_id: int) -> dict:
        """The order's current delivery: its active one, or else the most recent. A manager can ask
        about any order; everyone else only about their own orders (404 otherwise, as for orders)."""
        order = self.order_repository.get_by_id(order_id)
        if order is None or (account["role"] != MANAGER and order["customer_id"] != account["id"]):
            raise OrderNotFoundError(order_id)
        deliveries = self.delivery_repository.get_for_order(order_id)
        if not deliveries:
            raise NoDeliveryForOrderError(order_id)
        return deliveries[-1]

    def get_for_account(self, account: dict, delivery_id: int) -> dict:
        """A manager can read any delivery; a driver only the deliveries assigned to them; a customer
        only the deliveries of their own orders. Anything else is reported as not found (404), so the
        response does not reveal which delivery ids exist."""
        delivery = self.get(delivery_id)
        if account["role"] == MANAGER:
            return delivery
        if account["role"] == DRIVER:
            if delivery["driver_id"] != account["id"]:
                raise DeliveryNotFoundError(delivery_id)
            return delivery
        order = self.order_repository.get_by_id(delivery["order_id"])
        if order is None or order["customer_id"] != account["id"]:
            raise DeliveryNotFoundError(delivery_id)
        return delivery

    def update_status(self, account: dict, delivery_id: int, new_status: str) -> dict:
        """Move a delivery along `DELIVERY_TRANSITIONS` and keep its order in step (7.3).

        The assigned driver or a manager can mark it `picked_up` (order → `out_for_delivery`) and then
        `delivered` (order → `delivered`); only a manager can cancel a `pending` or `assigned` delivery
        (the order stays `ready`, so a new delivery can be created). 404 for a delivery the account may
        not see, 403 for a customer or a driver cancelling, 409 for a move either table refuses.
        """
        if account["role"] not in (MANAGER, DRIVER):
            raise DeliveryStatusRoleError(new_status)
        with transaction(self.delivery_repository, self.order_repository):
            delivery = self.get_for_account(account, delivery_id)
            if new_status == CANCELLED and account["role"] != MANAGER:
                raise DeliveryStatusRoleError(new_status)
            check_delivery_transition(delivery["status"], new_status)
            if new_status in NEEDS_DRIVER and delivery["driver_id"] is None:
                raise DeliveryHasNoDriverError(delivery, new_status)

            order = self.order_repository.get_by_id(delivery["order_id"])
            if order is None:
                raise OrderNotFoundError(delivery["order_id"])
            check_incomplete_move(delivery, order, new_status)
            order_status = ORDER_STATUS_FOR_DELIVERY.get(new_status)
            # Already there only if an earlier call saved the order but not the delivery: finish that job
            move_order = order_status is not None and order["status"] != order_status
            if move_order:
                check_transition(order["status"], order_status)

            # Everything is valid: order first, then delivery (see the class docstring)
            timestamp = (order.get("updated_at") or now()) if order_status and not move_order else now()
            orders_before = self.order_repository.get_all() if move_order else None
            if move_order:
                self.order_repository.update_status(order["id"], order_status, timestamp)
            try:
                updated = self.delivery_repository.update(delivery_id, {"status": new_status, "updated_at": timestamp})
            except OSError:
                if orders_before is not None:
                    try:
                        self.order_repository.save(orders_before)
                    except OSError:
                        # Keep the original error. The incomplete-move guard permits only recovery.
                        logger.exception("Could not roll back order %s after a delivery save error", order["id"])
                raise
        # Only once both saves succeeded, outside the locks (see app/services/notifier.py)
        self.notifier.delivery_status_changed(updated, order)
        return updated

    def complete(self, account: dict, delivery_id: int) -> dict:
        """Mark a picked-up delivery `delivered`, which also sets its order to `delivered`."""
        return self.update_status(account, delivery_id, DELIVERED)
