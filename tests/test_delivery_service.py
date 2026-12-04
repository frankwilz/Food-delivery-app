"""7.2 (#130): creating a delivery for a ready order and assigning a driver.

Every test starts from its own copy of the committed demo data (see the `demo` fixture):
order 8 is `ready` with pending delivery 5, order 7 is `out_for_delivery` with picked-up delivery 4,
and Eli (account 5) is the only driver.
"""

import json
import shutil
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.core import config
from app.core.config import BASE_DIR
from app.core.errors import ConflictError, NotFoundError
from app.repositories.customer_repository import CustomerRepository
from app.repositories.delivery_repository import DeliveryRepository
from app.repositories.order_repository import OrderRepository
from app.schemas.delivery import ASSIGNED, CANCELLED, PENDING
from app.services.delivery_service import (
    ActiveDeliveryExistsError,
    DeliveryNotFoundError,
    DeliveryService,
    DriverCannotChangeError,
    DriverNotFoundError,
    NotAnActiveDriverError,
    OrderNotReadyError,
)
from app.services.order_service import OrderNotFoundError
from data_consistency import load_and_check

READY_ORDER = 8  # its pending delivery is 5
PENDING_DELIVERY = 5
PICKED_UP_DELIVERY = 4
DELIVERED_DELIVERY = 1
ELI = 5  # the demo driver
ANA, DEV, CHLOE = 1, 4, 3  # a customer, the manager, a deactivated customer
NOT_READY_ORDERS = {1: "placed", 9: "preparing", 7: "out_for_delivery", 3: "delivered", 6: "cancelled"}


@pytest.fixture
def demo(tmp_path):
    """The committed carts, orders and deliveries (conftest.py starts every test with them empty)."""
    for name in ("carts.json", "orders.json", "deliveries.json"):
        shutil.copy(BASE_DIR / "data" / name, tmp_path / name)


def deliveries() -> list[dict]:
    return json.loads(config.DELIVERIES_FILE.read_text(encoding="utf-8"))


def write_deliveries(records: list[dict]) -> None:
    config.DELIVERIES_FILE.write_text(json.dumps(records, indent=4), encoding="utf-8")


def without_delivery(delivery_id: int) -> None:
    write_deliveries([d for d in deliveries() if d["id"] != delivery_id])


def add_account(**fields) -> int:
    accounts = json.loads(config.CUSTOMERS_FILE.read_text(encoding="utf-8"))
    account = {
        "id": max(a["id"] for a in accounts) + 1,
        "name": "Test Account",
        "email": f"test{len(accounts)}@example.com",
        "delivery_address": "1 Test Street",
        "password_hash": accounts[0]["password_hash"],
        "role": "driver",
        "is_active": True,
        **fields,
    }
    config.CUSTOMERS_FILE.write_text(json.dumps([*accounts, account], indent=4), encoding="utf-8")
    return account["id"]


def service() -> DeliveryService:
    return DeliveryService(
        DeliveryRepository(config.DELIVERIES_FILE),
        OrderRepository(config.ORDERS_FILE),
        CustomerRepository(config.CUSTOMERS_FILE),
    )


def file_bytes() -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in (config.DELIVERIES_FILE, config.ORDERS_FILE)}


# --- create_for_order ---


def test_the_demo_data_is_as_these_tests_expect(demo):
    orders = {o["id"]: o["status"] for o in json.loads(config.ORDERS_FILE.read_text(encoding="utf-8"))}
    assert orders[READY_ORDER] == "ready"
    assert {i: orders[i] for i in NOT_READY_ORDERS} == NOT_READY_ORDERS
    by_id = {d["id"]: d for d in deliveries()}
    assert (by_id[PENDING_DELIVERY]["order_id"], by_id[PENDING_DELIVERY]["status"]) == (READY_ORDER, PENDING)


def test_creates_a_pending_delivery_for_a_ready_order(demo):
    without_delivery(PENDING_DELIVERY)

    created = service().create_for_order(READY_ORDER)

    assert (created["order_id"], created["driver_id"], created["status"]) == (READY_ORDER, None, PENDING)
    assert created["created_at"] == created["updated_at"]
    assert created in deliveries()
    load_and_check(config.DELIVERIES_FILE.parent)


def test_creating_with_a_driver_makes_it_assigned(demo):
    without_delivery(PENDING_DELIVERY)

    created = service().create_for_order(READY_ORDER, driver_id=ELI)

    assert (created["driver_id"], created["status"]) == (ELI, ASSIGNED)
    load_and_check(config.DELIVERIES_FILE.parent)


def test_second_active_delivery_for_the_same_order_is_rejected(demo):
    before = file_bytes()

    with pytest.raises(ActiveDeliveryExistsError) as refused:
        service().create_for_order(READY_ORDER)

    assert isinstance(refused.value, ConflictError)
    assert f"({PENDING_DELIVERY}, 'pending')" in str(refused.value)
    assert file_bytes() == before


def test_an_assigned_delivery_also_blocks_a_second_one(demo):
    without_delivery(PENDING_DELIVERY)
    service().create_for_order(READY_ORDER, driver_id=ELI)

    with pytest.raises(ActiveDeliveryExistsError):
        service().create_for_order(READY_ORDER)


def test_a_cancelled_delivery_can_be_followed_by_a_new_one(demo):
    write_deliveries([{**d, "status": CANCELLED} if d["id"] == PENDING_DELIVERY else d for d in deliveries()])

    created = service().create_for_order(READY_ORDER)

    assert created["status"] == PENDING
    assert [d["status"] for d in deliveries() if d["order_id"] == READY_ORDER] == [CANCELLED, PENDING]


@pytest.mark.parametrize("order_id", NOT_READY_ORDERS)
def test_order_must_be_ready(demo, order_id):
    write_deliveries([])  # so the only reason to refuse is the order's status
    before = file_bytes()

    with pytest.raises(OrderNotReadyError) as refused:
        service().create_for_order(order_id)

    assert isinstance(refused.value, ConflictError)
    assert f"'{NOT_READY_ORDERS[order_id]}'" in str(refused.value)
    assert file_bytes() == before


def test_unknown_order_is_404(demo):
    with pytest.raises(OrderNotFoundError):
        service().create_for_order(999)


# --- who can be the driver ---


@pytest.mark.parametrize("account", [ANA, DEV], ids=["customer", "manager"])
def test_a_non_driver_cannot_be_assigned(demo, account):
    without_delivery(PENDING_DELIVERY)
    before = file_bytes()

    with pytest.raises(NotAnActiveDriverError, match="not a driver"):
        service().create_for_order(READY_ORDER, driver_id=account)
    assert file_bytes() == before


def test_a_deactivated_driver_cannot_be_assigned(demo):
    without_delivery(PENDING_DELIVERY)
    retired = add_account(is_active=False)
    before = file_bytes()

    with pytest.raises(NotAnActiveDriverError, match="deactivated"):
        service().create_for_order(READY_ORDER, driver_id=retired)
    assert file_bytes() == before


def test_a_deactivated_driver_cannot_be_given_a_delivery(demo):
    retired = add_account(is_active=False)
    before = file_bytes()

    with pytest.raises(NotAnActiveDriverError, match="deactivated"):
        service().assign_driver(PENDING_DELIVERY, retired)
    assert file_bytes() == before


def test_a_deactivated_customer_is_not_a_driver_either(demo):
    with pytest.raises(NotAnActiveDriverError):
        service().assign_driver(PENDING_DELIVERY, CHLOE)


def test_an_unknown_driver_is_404(demo):
    with pytest.raises(DriverNotFoundError) as refused:
        service().assign_driver(PENDING_DELIVERY, 999)
    assert isinstance(refused.value, NotFoundError)


# --- assign_driver ---


def test_assigning_a_driver_to_a_pending_delivery_makes_it_assigned(demo):
    assigned = service().assign_driver(PENDING_DELIVERY, ELI)

    assert (assigned["driver_id"], assigned["status"]) == (ELI, ASSIGNED)
    assert assigned["updated_at"] > assigned["created_at"]
    assert next(d for d in deliveries() if d["id"] == PENDING_DELIVERY) == assigned
    load_and_check(config.DELIVERIES_FILE.parent)


def test_an_assigned_delivery_can_be_given_another_driver(demo):
    second_driver = add_account(name="Second Driver")
    service().assign_driver(PENDING_DELIVERY, ELI)

    reassigned = service().assign_driver(PENDING_DELIVERY, second_driver)

    assert (reassigned["driver_id"], reassigned["status"]) == (second_driver, ASSIGNED)


@pytest.mark.parametrize("delivery_id", [PICKED_UP_DELIVERY, DELIVERED_DELIVERY], ids=["picked_up", "delivered"])
def test_the_driver_cannot_change_once_picked_up(demo, delivery_id):
    before = file_bytes()

    with pytest.raises(DriverCannotChangeError):
        service().assign_driver(delivery_id, ELI)
    assert file_bytes() == before


def test_a_cancelled_delivery_cannot_get_a_driver(demo):
    write_deliveries([{**d, "status": CANCELLED} if d["id"] == PENDING_DELIVERY else d for d in deliveries()])

    with pytest.raises(DriverCannotChangeError):
        service().assign_driver(PENDING_DELIVERY, ELI)


def test_unknown_delivery_is_404(demo):
    with pytest.raises(DeliveryNotFoundError):
        service().assign_driver(999, ELI)


# --- concurrency ---


def test_two_managers_creating_at_once_make_one_delivery(demo):
    without_delivery(PENDING_DELIVERY)

    def attempt(_):
        try:
            return service().create_for_order(READY_ORDER)
        except ActiveDeliveryExistsError:
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(attempt, range(8)))

    assert sum(result is not None for result in results) == 1
    assert len([d for d in deliveries() if d["order_id"] == READY_ORDER]) == 1
