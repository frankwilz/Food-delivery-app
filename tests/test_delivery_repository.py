"""7.1: the Delivery schema, deliveries.json and DeliveryRepository.

Every test works on its own temp copy of the data files (see the isolated_data fixture in conftest.py).
"""

import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.api.dependencies import get_delivery_repository
from app.core import config
from app.core.config import BASE_DIR
from app.repositories.delivery_repository import DeliveryRepository
from app.schemas.delivery import (
    ACTIVE_DELIVERY_STATUSES,
    ASSIGNED,
    CANCELLED,
    DELIVERED,
    DELIVERY_STATUSES,
    PENDING,
    PICKED_UP,
    Delivery,
)
from data_consistency import load_and_check

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc).isoformat()


def repo() -> DeliveryRepository:
    return DeliveryRepository(config.DELIVERIES_FILE)


def new_delivery(order_id: int, status: str = PENDING, driver_id: int | None = None) -> dict:
    """The fields a service would pass to create(); the repository adds the id."""
    return {"order_id": order_id, "driver_id": driver_id, "status": status, "created_at": NOW, "updated_at": NOW}


def write_deliveries(records: list[dict]) -> None:
    config.DELIVERIES_FILE.write_text(json.dumps(records), encoding="utf-8")


# --- schema ---


def test_statuses_are_in_lifecycle_order():
    assert DELIVERY_STATUSES == ("pending", "assigned", "picked_up", "delivered", "cancelled")
    assert ACTIVE_DELIVERY_STATUSES == (PENDING, ASSIGNED, PICKED_UP)


def test_a_created_delivery_matches_the_schema():
    created = repo().create(new_delivery(order_id=1))

    assert Delivery.model_validate(created).driver_id is None


def test_schema_rejects_an_unknown_status():
    with pytest.raises(ValidationError):
        Delivery.model_validate({"id": 1, **new_delivery(order_id=1, status="lost")})


# --- repository ---


def test_starts_empty():
    assert repo().get_all() == []


def test_dependency_builds_the_repository_on_the_configured_file():
    assert get_delivery_repository().file_path == config.DELIVERIES_FILE


def test_create_assigns_increasing_ids_and_saves_to_file():
    first = repo().create(new_delivery(order_id=1))
    second = repo().create(new_delivery(order_id=2))

    assert (first["id"], second["id"]) == (1, 2)
    on_disk = json.loads(config.DELIVERIES_FILE.read_text(encoding="utf-8"))
    assert [d["id"] for d in on_disk] == [1, 2]


def test_create_ignores_a_caller_supplied_id():
    repo().create(new_delivery(order_id=1))
    created = repo().create({"id": 1, **new_delivery(order_id=2)})

    assert created["id"] == 2


def test_lookups_by_id_order_and_driver():
    cancelled = repo().create(new_delivery(order_id=7, status=CANCELLED))
    active = repo().create(new_delivery(order_id=7, status=ASSIGNED, driver_id=5))
    other = repo().create(new_delivery(order_id=8, status=DELIVERED, driver_id=5))

    assert repo().get_by_id(active["id"]) == active
    assert repo().get_by_id(999) is None
    assert repo().get_for_order(7) == [cancelled, active]
    assert repo().get_active_for_order(7) == active
    assert repo().get_active_for_order(8) is None  # delivered is not active
    assert repo().get_for_order(999) == [] and repo().get_active_for_order(999) is None
    assert repo().get_by_driver(5) == [active, other]
    assert repo().get_by_driver(6) == []


def test_update_changes_fields_but_not_id_or_order_id():
    created = repo().create(new_delivery(order_id=3))

    updated = repo().update(created["id"], {"id": 50, "order_id": 99, "status": ASSIGNED, "driver_id": 8})

    assert (updated["id"], updated["order_id"]) == (created["id"], 3)
    assert (updated["status"], updated["driver_id"]) == (ASSIGNED, 8)
    assert repo().get_by_id(created["id"]) == updated
    assert repo().update(999, {"status": DELIVERED}) is None


def test_save_leaves_no_temp_files_behind():
    repo().create(new_delivery(order_id=1))

    assert list(config.DELIVERIES_FILE.parent.glob("*.tmp")) == []


def test_concurrent_creates_never_reuse_an_id():
    with ThreadPoolExecutor(max_workers=8) as pool:
        created = list(pool.map(lambda n: repo().create(new_delivery(order_id=n)), range(40)))

    assert sorted(d["id"] for d in created) == list(range(1, 41))
    assert len(repo().get_all()) == 40


# --- data consistency (tests/data_consistency.py) ---


@pytest.fixture
def order_id(tmp_path) -> int:
    """Use the committed carts and orders, so deliveries have a real order to point to."""
    for file_name in ("carts.json", "orders.json"):
        shutil.copy(BASE_DIR / "data" / file_name, tmp_path / file_name)
    orders = json.loads((tmp_path / "orders.json").read_text(encoding="utf-8"))
    if not orders:
        pytest.skip("data/orders.json has no orders to deliver")
    return orders[0]["id"]


def account_id_with_role(tmp_path, role: str) -> int:
    accounts = json.loads((tmp_path / "customers.json").read_text(encoding="utf-8"))
    return next(account["id"] for account in accounts if account["role"] == role)


@pytest.fixture
def driver_id(tmp_path) -> int:
    return account_id_with_role(tmp_path, "driver")


def test_consistency_accepts_valid_deliveries(tmp_path, order_id, driver_id):
    # A cancelled delivery followed by a new active one for the same order is allowed
    write_deliveries([
        {"id": 1, **new_delivery(order_id, status=CANCELLED, driver_id=driver_id)},
        {"id": 2, **new_delivery(order_id, status=ASSIGNED, driver_id=driver_id)},
    ])

    assert set(load_and_check(tmp_path)["deliveries"]) == {1, 2}


@pytest.mark.parametrize("cancelled_driver", ["none", "driver"])
def test_consistency_accepts_a_cancelled_delivery_with_or_without_a_driver(tmp_path, order_id, driver_id, cancelled_driver):
    chosen = None if cancelled_driver == "none" else driver_id
    write_deliveries([{"id": 1, **new_delivery(order_id, status=CANCELLED, driver_id=chosen)}])

    load_and_check(tmp_path)


def test_consistency_rejects_a_delivery_for_a_missing_order(tmp_path):
    write_deliveries([{"id": 1, **new_delivery(order_id=999)}])

    with pytest.raises(AssertionError, match="no such order"):
        load_and_check(tmp_path)


@pytest.mark.parametrize("second_status", [PENDING, ASSIGNED, PICKED_UP])
def test_consistency_rejects_two_active_deliveries_for_one_order(tmp_path, order_id, driver_id, second_status):
    second_driver = None if second_status == PENDING else driver_id
    write_deliveries([
        {"id": 1, **new_delivery(order_id, status=ASSIGNED, driver_id=driver_id)},
        {"id": 2, **new_delivery(order_id, status=second_status, driver_id=second_driver)},
    ])

    with pytest.raises(AssertionError, match="two active deliveries"):
        load_and_check(tmp_path)


@pytest.mark.parametrize("who", ["customer", "manager", "missing"])
def test_consistency_rejects_a_driver_id_that_is_not_a_driver(tmp_path, order_id, who):
    not_a_driver = 999 if who == "missing" else account_id_with_role(tmp_path, who)
    write_deliveries([{"id": 1, **new_delivery(order_id, status=ASSIGNED, driver_id=not_a_driver)}])

    with pytest.raises(AssertionError, match="is not a driver"):
        load_and_check(tmp_path)


@pytest.mark.parametrize(
    ("status", "has_driver"), [(PENDING, True), (ASSIGNED, False), (PICKED_UP, False), (DELIVERED, False)]
)
def test_consistency_rejects_a_driver_that_does_not_match_the_status(tmp_path, order_id, driver_id, status, has_driver):
    chosen = driver_id if has_driver else None
    write_deliveries([{"id": 1, **new_delivery(order_id, status=status, driver_id=chosen)}])

    with pytest.raises(AssertionError, match="driver_id does not match"):
        load_and_check(tmp_path)
