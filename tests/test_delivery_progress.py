"""7.3 (#131): delivery progress and completion, keeping the order in step.

Every test starts from its own copy of the committed demo data (the `demo` fixture):
order 8 is `ready` with pending delivery 5, order 7 is `out_for_delivery` with picked-up delivery 4
(driver Eli), and order 3 is `delivered` with delivered delivery 1. Order 8 belongs to Ben (2).
"""

import json
import shutil
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.core import config
from app.core.config import BASE_DIR
from app.core.errors import ConflictError, ForbiddenError
from app.repositories.customer_repository import CustomerRepository
from app.repositories.delivery_repository import DeliveryRepository
from app.repositories.order_repository import OrderRepository
from app.schemas.delivery import ASSIGNED, CANCELLED, DELIVERED, PENDING, PICKED_UP
from app.services.delivery_service import (
    ORDER_STATUS_FOR_DELIVERY,
    DeliveryHasNoDriverError,
    DeliveryNotFoundError,
    DeliveryService,
    DeliveryStatusRoleError,
    InvalidDeliveryTransitionError,
)
from app.services.order_service import InvalidStatusTransitionError
from data_consistency import load_and_check

ANA, BEN = {"id": 1, "role": "customer"}, {"id": 2, "role": "customer"}
DEV = {"id": 4, "role": "manager"}
ELI = {"id": 5, "role": "driver"}
READY_ORDER, PENDING_DELIVERY = 8, 5
OUT_ORDER, PICKED_UP_DELIVERY = 7, 4
DELIVERED_DELIVERY = 1


@pytest.fixture
def demo(tmp_path):
    for name in ("carts.json", "orders.json", "deliveries.json"):
        shutil.copy(BASE_DIR / "data" / name, tmp_path / name)


def service() -> DeliveryService:
    return DeliveryService(
        DeliveryRepository(config.DELIVERIES_FILE),
        OrderRepository(config.ORDERS_FILE),
        CustomerRepository(config.CUSTOMERS_FILE),
    )


def load(path) -> dict[int, dict]:
    return {record["id"]: record for record in json.loads(path.read_text(encoding="utf-8"))}


def order(order_id: int) -> dict:
    return load(config.ORDERS_FILE)[order_id]


def delivery(delivery_id: int) -> dict:
    return load(config.DELIVERIES_FILE)[delivery_id]


def file_bytes() -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in (config.DELIVERIES_FILE, config.ORDERS_FILE)}


def assert_in_step(delivery_id: int) -> None:
    """The delivery and its order agree: pending/assigned/cancelled ↔ ready, picked_up ↔ out_for_delivery,
    delivered ↔ delivered. Also runs the shared data consistency check."""
    saved = delivery(delivery_id)
    expected = ORDER_STATUS_FOR_DELIVERY.get(saved["status"], "ready")
    assert order(saved["order_id"])["status"] == expected, (saved["status"], order(saved["order_id"])["status"])
    load_and_check(config.DELIVERIES_FILE.parent)


def add_driver() -> dict:
    accounts = json.loads(config.CUSTOMERS_FILE.read_text(encoding="utf-8"))
    driver = {**next(a for a in accounts if a["role"] == "driver"), "id": 99, "email": "second.driver@example.com"}
    config.CUSTOMERS_FILE.write_text(json.dumps([*accounts, driver], indent=4), encoding="utf-8")
    return {"id": 99, "role": "driver"}


def assigned_to_eli() -> int:
    service().assign_driver(PENDING_DELIVERY, ELI["id"])
    return PENDING_DELIVERY


# --- moving forward keeps the order in step ---


@pytest.mark.parametrize("account", [ELI, DEV], ids=["assigned driver", "manager"])
def test_picking_up_sets_the_order_out_for_delivery(demo, account):
    delivery_id = assigned_to_eli()

    moved = service().update_status(account, delivery_id, PICKED_UP)

    assert moved["status"] == PICKED_UP
    assert order(READY_ORDER)["status"] == "out_for_delivery"
    # One time for both changes, so the two records agree on when it happened
    assert order(READY_ORDER)["updated_at"] == moved["updated_at"]
    assert_in_step(delivery_id)


@pytest.mark.parametrize("account", [ELI, DEV], ids=["assigned driver", "manager"])
def test_completing_sets_the_order_delivered(demo, account):
    done = service().complete(account, PICKED_UP_DELIVERY)

    assert done["status"] == DELIVERED
    assert order(OUT_ORDER)["status"] == "delivered"
    assert_in_step(PICKED_UP_DELIVERY)


def test_the_whole_delivery_from_ready_to_delivered_stays_in_step(demo):
    delivery_id = PENDING_DELIVERY
    assert_in_step(delivery_id)
    service().assign_driver(delivery_id, ELI["id"])
    assert_in_step(delivery_id)
    service().update_status(ELI, delivery_id, PICKED_UP)
    assert_in_step(delivery_id)
    service().complete(ELI, delivery_id)
    assert_in_step(delivery_id)
    assert (delivery(delivery_id)["status"], order(READY_ORDER)["status"]) == (DELIVERED, "delivered")


def test_a_status_change_never_rewrites_the_order_snapshot(demo):
    before = order(OUT_ORDER)

    service().complete(ELI, PICKED_UP_DELIVERY)

    after = order(OUT_ORDER)
    assert {k: v for k, v in after.items() if k not in ("status", "updated_at")} == {
        k: v for k, v in before.items() if k not in ("status", "updated_at")
    }


# --- cancelling ---


@pytest.mark.parametrize("assign", [False, True], ids=["pending", "assigned"])
def test_a_manager_can_cancel_and_the_order_stays_ready(demo, assign):
    if assign:
        assigned_to_eli()
    orders_before = config.ORDERS_FILE.read_bytes()

    cancelled = service().update_status(DEV, PENDING_DELIVERY, CANCELLED)

    assert cancelled["status"] == CANCELLED
    assert config.ORDERS_FILE.read_bytes() == orders_before
    # The order is still ready, so a new delivery can be created
    assert service().create_for_order(READY_ORDER)["status"] == PENDING


def test_a_driver_cannot_cancel(demo):
    delivery_id = assigned_to_eli()
    before = file_bytes()

    with pytest.raises(DeliveryStatusRoleError) as refused:
        service().update_status(ELI, delivery_id, CANCELLED)

    assert isinstance(refused.value, ForbiddenError)
    assert file_bytes() == before


def test_a_picked_up_delivery_cannot_be_cancelled(demo):
    with pytest.raises(InvalidDeliveryTransitionError):
        service().update_status(DEV, PICKED_UP_DELIVERY, CANCELLED)


# --- refused moves change nothing ---


@pytest.mark.parametrize(
    ("delivery_id", "new_status"),
    [
        (PENDING_DELIVERY, PICKED_UP),  # no driver yet: pending can only be assigned or cancelled
        (PENDING_DELIVERY, DELIVERED),
        (PICKED_UP_DELIVERY, PICKED_UP),  # staying put is not a move
        (DELIVERED_DELIVERY, DELIVERED),
        (DELIVERED_DELIVERY, CANCELLED),
    ],
)
def test_moves_the_table_does_not_allow_return_409_and_change_nothing(demo, delivery_id, new_status):
    before = file_bytes()

    with pytest.raises(InvalidDeliveryTransitionError) as refused:
        service().update_status(DEV, delivery_id, new_status)

    assert isinstance(refused.value, ConflictError)
    assert file_bytes() == before


def test_skipping_picked_up_is_refused(demo):
    delivery_id = assigned_to_eli()
    before = file_bytes()

    with pytest.raises(InvalidDeliveryTransitionError, match="allowed next: picked_up, cancelled"):
        service().complete(ELI, delivery_id)
    assert file_bytes() == before


def test_an_assigned_delivery_without_a_driver_cannot_be_picked_up(demo):
    # Only possible if deliveries.json was edited by hand; the API never saves this
    records = json.loads(config.DELIVERIES_FILE.read_text(encoding="utf-8"))
    for record in records:
        if record["id"] == PENDING_DELIVERY:
            record["status"] = ASSIGNED
    config.DELIVERIES_FILE.write_text(json.dumps(records), encoding="utf-8")
    before = file_bytes()

    with pytest.raises(DeliveryHasNoDriverError):
        service().update_status(DEV, PENDING_DELIVERY, PICKED_UP)
    assert file_bytes() == before


def test_an_order_that_cannot_move_stops_the_delivery_too(demo):
    # Only possible if orders.json was edited by hand: the order went back to `preparing`
    delivery_id = assigned_to_eli()
    records = json.loads(config.ORDERS_FILE.read_text(encoding="utf-8"))
    for record in records:
        if record["id"] == READY_ORDER:
            record["status"] = "preparing"
    config.ORDERS_FILE.write_text(json.dumps(records, indent=4), encoding="utf-8")
    before = file_bytes()

    with pytest.raises(InvalidStatusTransitionError):
        service().update_status(ELI, delivery_id, PICKED_UP)
    assert file_bytes() == before


# --- who may move a delivery ---


def test_another_driver_gets_404(demo):
    other = add_driver()
    delivery_id = assigned_to_eli()
    before = file_bytes()

    with pytest.raises(DeliveryNotFoundError):
        service().update_status(other, delivery_id, PICKED_UP)
    assert file_bytes() == before


@pytest.mark.parametrize("customer", [BEN, ANA], ids=["the order's customer", "another customer"])
def test_customers_cannot_move_a_delivery(demo, customer):
    delivery_id = assigned_to_eli()
    before = file_bytes()

    with pytest.raises(DeliveryStatusRoleError):
        service().update_status(customer, delivery_id, PICKED_UP)
    assert file_bytes() == before


def test_who_can_read_a_delivery(demo):
    delivery_id = assigned_to_eli()

    assert service().get_for_account(DEV, delivery_id)["id"] == delivery_id
    assert service().get_for_account(ELI, delivery_id)["id"] == delivery_id
    assert service().get_for_account(BEN, delivery_id)["id"] == delivery_id  # Ben's order
    for outsider in (ANA, add_driver()):
        with pytest.raises(DeliveryNotFoundError):
            service().get_for_account(outsider, delivery_id)


# --- a failed save, and recovery ---


@pytest.mark.parametrize("move", [PICKED_UP, DELIVERED])
def test_delivery_save_failure_rolls_back_the_order_and_retry_succeeds(demo, monkeypatch, move):
    delivery_id = assigned_to_eli() if move == PICKED_UP else PICKED_UP_DELIVERY
    before = file_bytes()
    real_update = DeliveryRepository.update

    def failing_update(self, *args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(DeliveryRepository, "update", failing_update)
    with pytest.raises(OSError, match="disk full"):
        service().update_status(ELI, delivery_id, move)
    assert file_bytes() == before
    assert_in_step(delivery_id)

    monkeypatch.setattr(DeliveryRepository, "update", real_update)
    service().update_status(ELI, delivery_id, move)
    assert_in_step(delivery_id)


@pytest.mark.parametrize("move", [PICKED_UP, DELIVERED])
def test_failed_rollback_blocks_other_moves_but_allows_the_original_retry(demo, monkeypatch, move):
    delivery_id = assigned_to_eli() if move == PICKED_UP else PICKED_UP_DELIVERY
    real_update, real_save = DeliveryRepository.update, OrderRepository.save
    saves = 0

    def failing_update(self, *args, **kwargs):
        raise OSError("delivery save failed")

    def fail_rollback(self, records):
        nonlocal saves
        saves += 1
        if saves > 1:
            raise OSError("rollback failed")
        return real_save(self, records)

    monkeypatch.setattr(DeliveryRepository, "update", failing_update)
    monkeypatch.setattr(OrderRepository, "save", fail_rollback)
    with pytest.raises(OSError, match="delivery save failed"):
        service().update_status(ELI, delivery_id, move)
    assert saves == 2
    order_id = delivery(delivery_id)["order_id"]
    saved_order = order(order_id)
    assert saved_order["status"] == ("out_for_delivery" if move == PICKED_UP else "delivered")

    monkeypatch.setattr(DeliveryRepository, "update", real_update)
    monkeypatch.setattr(OrderRepository, "save", real_save)
    before = file_bytes()
    with pytest.raises(ConflictError):
        service().update_status(DEV, delivery_id, CANCELLED)
    with pytest.raises(ConflictError):
        service().assign_driver(delivery_id, ELI["id"])
    assert file_bytes() == before

    service().update_status(ELI, delivery_id, move)
    assert order(order_id) == saved_order
    assert delivery(delivery_id)["updated_at"] == saved_order["updated_at"]
    assert_in_step(delivery_id)


def test_cancellation_after_a_rolled_back_pickup_does_not_strand_the_order(demo, monkeypatch):
    delivery_id = assigned_to_eli()
    real_update = DeliveryRepository.update
    def failing_update(self, *args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(DeliveryRepository, "update", failing_update)
    with pytest.raises(OSError):
        service().update_status(ELI, delivery_id, PICKED_UP)
    monkeypatch.setattr(DeliveryRepository, "update", real_update)
    service().update_status(DEV, delivery_id, CANCELLED)
    assert order(READY_ORDER)["status"] == "ready"
    assert service().create_for_order(READY_ORDER)["status"] == PENDING


def test_if_the_order_save_fails_nothing_changes(demo, monkeypatch):
    before = file_bytes()

    def failing_update_status(self, *args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(OrderRepository, "update_status", failing_update_status)
    with pytest.raises(OSError):
        service().complete(ELI, PICKED_UP_DELIVERY)

    assert file_bytes() == before


# --- concurrency ---


def test_completing_twice_at_once_moves_the_order_once(demo):
    def attempt(_):
        try:
            return service().complete(ELI, PICKED_UP_DELIVERY)
        except InvalidDeliveryTransitionError:
            return None

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(attempt, range(6)))

    assert sum(result is not None for result in results) == 1
    assert_in_step(PICKED_UP_DELIVERY)
