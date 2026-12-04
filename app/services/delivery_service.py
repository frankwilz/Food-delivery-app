from datetime import datetime, timezone

from app.core.errors import ConflictError, NotFoundError
from app.repositories.customer_repository import CustomerRepository
from app.repositories.delivery_repository import DeliveryRepository
from app.repositories.json_repository import transaction
from app.repositories.order_repository import OrderRepository
from app.schemas.delivery import ASSIGNED, CANCELLED, DELIVERED, PENDING, PICKED_UP
from app.schemas.order import READY
from app.services.order_service import OrderNotFoundError

DRIVER_ROLE = "driver"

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


class DriverNotFoundError(NotFoundError):
    def __init__(self, driver_id: int):
        super().__init__(f"Driver {driver_id} not found")


class NotAnActiveDriverError(ConflictError):
    def __init__(self, account: dict):
        reason = "is deactivated" if not account["is_active"] else f"is a {account['role']}, not a {DRIVER_ROLE}"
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


def check_delivery_transition(current: str, new: str) -> None:
    """Raise `InvalidDeliveryTransitionError` (409) unless the table allows moving from `current` to `new`."""
    if new not in DELIVERY_TRANSITIONS.get(current, ()):
        raise InvalidDeliveryTransitionError(current, new)


class DeliveryService:
    """Creating deliveries and assigning drivers (7.2).

    Every check runs before anything is written, under the deliveries and orders locks, so two
    managers cannot both create a delivery for the same order, and a failed request changes nothing.
    """

    def __init__(
        self,
        delivery_repository: DeliveryRepository,
        order_repository: OrderRepository,
        customer_repository: CustomerRepository,
    ):
        self.delivery_repository = delivery_repository
        self.order_repository = order_repository
        self.customer_repository = customer_repository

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
        if account["role"] != DRIVER_ROLE or not account["is_active"]:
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
            return self.delivery_repository.create(
                {
                    "order_id": order_id,
                    "driver_id": driver_id,
                    "status": PENDING if driver_id is None else ASSIGNED,
                    "created_at": timestamp,
                    "updated_at": timestamp,
                }
            )

    def assign_driver(self, delivery_id: int, driver_id: int) -> dict:
        """Set the driver of a `pending` delivery (it becomes `assigned`), or change the driver of an
        `assigned` one. Once the food is picked up the driver can no longer change (409)."""
        with transaction(self.delivery_repository):
            delivery = self.get(delivery_id)
            if delivery["status"] not in DRIVER_CHANGEABLE_STATUSES:
                raise DriverCannotChangeError(delivery)
            self.get_driver(driver_id)
            if delivery["status"] == PENDING:
                check_delivery_transition(PENDING, ASSIGNED)
            return self.delivery_repository.update(
                delivery_id, {"driver_id": driver_id, "status": ASSIGNED, "updated_at": now()}
            )
