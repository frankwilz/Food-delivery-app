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
from app.schemas.delivery import DELIVERY_STATUSES, Delivery
from data_consistency import load_and_check

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc).isoformat()


def repo() -> DeliveryRepository:
    return DeliveryRepository(config.DELIVERIES_FILE)


def new_delivery(order_id: int, status: str = "pending", driver_id: int | None = None) -> dict:
    """The fields a service would pass to create(); the repository adds the id."""
    return {"order_id": order_id, "driver_id": driver_id, "status": status, "created_at": NOW, "updated_at": NOW}


def write_deliveries(records: list[dict]) -> None:
    config.DELIVERIES_FILE.write_text(json.dumps(records), encoding="utf-8")


# --- schema ---


def test_statuses_are_in_lifecycle_order():
    assert DELIVERY_STATUSES == ("pending", "assigned", "picked_up", "delivered")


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


def test_get_by_id_and_by_order_id():
    created = repo().create(new_delivery(order_id=7))

    assert repo().get_by_id(created["id"]) == created
    assert repo().get_by_order_id(7) == created
    assert repo().get_by_id(999) is None
    assert repo().get_by_order_id(999) is None


def test_update_changes_fields_but_not_id_or_order_id():
    created = repo().create(new_delivery(order_id=3))

    updated = repo().update(created["id"], {"id": 50, "order_id": 99, "status": "assigned", "driver_id": 8})

    assert (updated["id"], updated["order_id"]) == (created["id"], 3)
    assert (updated["status"], updated["driver_id"]) == ("assigned", 8)
    assert repo().get_by_id(created["id"]) == updated
    assert repo().update(999, {"status": "delivered"}) is None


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
def data_with_orders(tmp_path) -> int:
    """Use the committed carts and orders, so deliveries have real orders to point to. Returns an order id."""
    for file_name in ("carts.json", "orders.json"):
        shutil.copy(BASE_DIR / "data" / file_name, tmp_path / file_name)
    orders = json.loads((tmp_path / "orders.json").read_text(encoding="utf-8"))
    if not orders:
        pytest.skip("data/orders.json has no orders to deliver")
    return orders[0]["id"]


def test_consistency_accepts_valid_deliveries(tmp_path, data_with_orders):
    write_deliveries([{"id": 1, **new_delivery(data_with_orders, status="assigned", driver_id=8)}])

    assert load_and_check(tmp_path)["deliveries"][1]["order_id"] == data_with_orders


def test_consistency_rejects_a_delivery_for_a_missing_order(tmp_path):
    write_deliveries([{"id": 1, **new_delivery(order_id=999)}])

    with pytest.raises(AssertionError, match="no such order"):
        load_and_check(tmp_path)


def test_consistency_rejects_two_deliveries_for_one_order(tmp_path, data_with_orders):
    write_deliveries([{"id": n, **new_delivery(data_with_orders)} for n in (1, 2)])

    with pytest.raises(AssertionError, match="two deliveries"):
        load_and_check(tmp_path)


@pytest.mark.parametrize(("status", "driver_id"), [("pending", 8), ("assigned", None), ("delivered", None)])
def test_consistency_rejects_a_driver_that_does_not_match_the_status(tmp_path, data_with_orders, status, driver_id):
    write_deliveries([{"id": 1, **new_delivery(data_with_orders, status=status, driver_id=driver_id)}])

    with pytest.raises(AssertionError, match="driver_id does not match"):
        load_and_check(tmp_path)
