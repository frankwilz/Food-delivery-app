"""7.4 (#132): the delivery endpoints and who may call them.

The 401/403 role checks of every route are also covered by tests/test_authorization_audit.py, from the
README route table; these tests cover the delivery-specific answers (404/409/422) and the full flow
over HTTP. Every test uses its own copy of the committed demo data (the `demo` fixture).
"""

import json
import shutil

import pytest

from app.core import config
from app.core.config import BASE_DIR
from app.core.security import create_access_token
from app.main import app
from app.repositories.delivery_repository import DeliveryRepository

ANA, BEN, DEV, ELI = 1, 2, 4, 5  # a customer, the customer of orders 7 and 8, the manager, the driver
READY_ORDER, PENDING_DELIVERY = 8, 5
OUT_ORDER, PICKED_UP_DELIVERY = 7, 4
PLACED_ORDER = 1

DELIVERY_ROUTES = [
    ("post", "/orders/{order_id}/delivery"),
    ("get", "/orders/{order_id}/delivery"),
    ("get", "/deliveries"),
    ("get", "/deliveries/mine"),
    ("get", "/deliveries/{delivery_id}"),
    ("patch", "/deliveries/{delivery_id}/driver"),
    ("patch", "/deliveries/{delivery_id}/status"),
    ("get", "/drivers"),
]


@pytest.fixture
def demo(tmp_path):
    for name in ("carts.json", "orders.json", "deliveries.json"):
        shutil.copy(BASE_DIR / "data" / name, tmp_path / name)


def as_(account_id: int) -> dict:
    return {"Authorization": f"Bearer {create_access_token(account_id)}"}


def file_bytes() -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in (config.DELIVERIES_FILE, config.ORDERS_FILE)}


def assert_error(response, status: int, contains: str = "") -> None:
    """The shared error format: exactly {"detail": "<message>"}."""
    assert response.status_code == status, response.json()
    body = response.json()
    assert set(body) == {"detail"} and isinstance(body["detail"], str)
    assert contains in body["detail"]


def free_ready_order() -> None:
    """Cancel the demo's pending delivery of order 8, so a new one can be created."""
    records = json.loads(config.DELIVERIES_FILE.read_text(encoding="utf-8"))
    for record in records:
        if record["id"] == PENDING_DELIVERY:
            record["status"] = "cancelled"
    config.DELIVERIES_FILE.write_text(json.dumps(records, indent=4), encoding="utf-8")


# --- the full flow over HTTP ---


@pytest.mark.parametrize("move", ["picked_up", "delivered"])
def test_second_save_error_is_500_and_keeps_order_and_delivery_consistent(client, demo, monkeypatch, move):
    delivery_id = PENDING_DELIVERY if move == "picked_up" else PICKED_UP_DELIVERY
    if move == "picked_up":
        assert client.patch(f"/deliveries/{delivery_id}/driver", json={"driver_id": ELI}, headers=as_(DEV)).status_code == 200
    before = file_bytes()
    real_update = DeliveryRepository.update
    def fail(self, *args, **kwargs):
        raise OSError("simulated delivery save failure")
    monkeypatch.setattr(DeliveryRepository, "update", fail)
    response = client.patch(f"/deliveries/{delivery_id}/status", json={"status": move}, headers=as_(ELI))
    assert_error(response, 500, "Data storage error")
    assert file_bytes() == before
    monkeypatch.setattr(DeliveryRepository, "update", real_update)
    assert client.patch(f"/deliveries/{delivery_id}/status", json={"status": move}, headers=as_(ELI)).status_code == 200


def test_cannot_cancel_or_reassign_a_pickup_interrupted_by_a_crash(client, demo):
    assert client.patch(f"/deliveries/{PENDING_DELIVERY}/driver", json={"driver_id": ELI}, headers=as_(DEV)).status_code == 200
    # Simulate a crash between the order save and the delivery save.
    records = json.loads(config.ORDERS_FILE.read_text())
    for record in records:
        if record["id"] == READY_ORDER:
            record["status"] = "out_for_delivery"
            record["updated_at"] = "2026-12-03T20:00:00+00:00"
    config.ORDERS_FILE.write_text(json.dumps(records))
    before = file_bytes()
    assert_error(client.patch(f"/deliveries/{PENDING_DELIVERY}/status", json={"status": "cancelled"}, headers=as_(DEV)), 409, "incomplete")
    assert_error(client.patch(f"/deliveries/{PENDING_DELIVERY}/driver", json={"driver_id": ELI}, headers=as_(DEV)), 409, "incomplete")
    assert file_bytes() == before
    repaired = client.patch(f"/deliveries/{PENDING_DELIVERY}/status", json={"status": "picked_up"}, headers=as_(ELI))
    assert repaired.status_code == 200
    assert repaired.json()["updated_at"] == "2026-12-03T20:00:00Z"


def test_ready_to_delivered_over_http(client, demo):
    assign = client.patch(f"/deliveries/{PENDING_DELIVERY}/driver", json={"driver_id": ELI}, headers=as_(DEV))
    assert assign.status_code == 200 and assign.json()["status"] == "assigned"

    mine = client.get("/deliveries/mine", headers=as_(ELI)).json()
    assert PENDING_DELIVERY in [d["id"] for d in mine]

    picked = client.patch(f"/deliveries/{PENDING_DELIVERY}/status", json={"status": "picked_up"}, headers=as_(ELI))
    assert picked.status_code == 200
    assert client.get(f"/orders/{READY_ORDER}", headers=as_(BEN)).json()["status"] == "out_for_delivery"

    done = client.patch(f"/deliveries/{PENDING_DELIVERY}/status", json={"status": "delivered"}, headers=as_(ELI))
    assert done.status_code == 200 and done.json()["status"] == "delivered"
    assert client.get(f"/orders/{READY_ORDER}", headers=as_(BEN)).json()["status"] == "delivered"
    # The customer follows the same delivery from their order
    assert client.get(f"/orders/{READY_ORDER}/delivery", headers=as_(BEN)).json() == done.json()


def test_manager_creates_a_delivery_with_or_without_a_driver(client, demo):
    free_ready_order()

    created = client.post(f"/orders/{READY_ORDER}/delivery", headers=as_(DEV))
    assert created.status_code == 201
    assert (created.json()["status"], created.json()["driver_id"]) == ("pending", None)

    client.patch(f"/deliveries/{created.json()['id']}/status", json={"status": "cancelled"}, headers=as_(DEV))
    with_driver = client.post(f"/orders/{READY_ORDER}/delivery", json={"driver_id": ELI}, headers=as_(DEV))
    assert with_driver.status_code == 201
    assert (with_driver.json()["status"], with_driver.json()["driver_id"]) == ("assigned", ELI)
    # The order's delivery is now the newest one
    assert client.get(f"/orders/{READY_ORDER}/delivery", headers=as_(DEV)).json() == with_driver.json()


def test_manager_lists_deliveries_and_drivers(client, demo):
    everything = client.get("/deliveries", headers=as_(DEV)).json()
    assert sorted(d["id"] for d in everything) == [1, 2, 3, 4, 5]
    assert [d["created_at"] for d in everything] == sorted((d["created_at"] for d in everything), reverse=True)
    assert [d["id"] for d in client.get("/deliveries?status=pending", headers=as_(DEV)).json()] == [PENDING_DELIVERY]
    assert client.get("/deliveries?status=lost", headers=as_(DEV)).status_code == 422

    assert client.get("/drivers", headers=as_(DEV)).json() == [{"id": ELI, "name": "Eli Nguyen"}]


def test_a_driver_lists_only_their_own_deliveries(client, demo):
    mine = client.get("/deliveries/mine", headers=as_(ELI)).json()
    assert {d["driver_id"] for d in mine} == {ELI}
    assert PENDING_DELIVERY not in [d["id"] for d in mine]  # pending has no driver yet


def test_a_drivers_list_says_where_to_collect_and_deliver(client, demo):
    """7.5: a driver cannot read the order, so their list carries its restaurant and address snapshot."""
    orders = {o["id"]: o for o in json.loads(config.ORDERS_FILE.read_text(encoding="utf-8"))}

    for delivery in client.get("/deliveries/mine", headers=as_(ELI)).json():
        order = orders[delivery["order_id"]]
        assert (delivery["restaurant_id"], delivery["delivery_address"]) == (
            order["restaurant_id"], order["delivery_address"]
        )
    assert client.get(f"/orders/{OUT_ORDER}", headers=as_(ELI)).status_code == 404


# --- 404: missing, or not yours ---


def test_reading_a_delivery_you_may_not_see_is_404(client, demo):
    assert client.get(f"/deliveries/{PICKED_UP_DELIVERY}", headers=as_(BEN)).status_code == 200  # Ben's order
    assert client.get(f"/deliveries/{PICKED_UP_DELIVERY}", headers=as_(ELI)).status_code == 200  # Eli's delivery
    assert_error(client.get(f"/deliveries/{PICKED_UP_DELIVERY}", headers=as_(ANA)), 404, "not found")
    assert_error(client.get(f"/deliveries/{PENDING_DELIVERY}", headers=as_(ELI)), 404)  # not assigned to Eli
    assert_error(client.get("/deliveries/999", headers=as_(DEV)), 404, "Delivery 999 not found")


def test_an_orders_delivery_is_404_for_other_customers_and_for_no_delivery(client, demo):
    assert_error(client.get(f"/orders/{READY_ORDER}/delivery", headers=as_(ANA)), 404, "Order 8 not found")
    assert_error(client.get(f"/orders/{PLACED_ORDER}/delivery", headers=as_(DEV)), 404, "no delivery yet")
    assert_error(client.get("/orders/999/delivery", headers=as_(DEV)), 404)


def test_a_driver_moving_another_drivers_delivery_is_404(client, demo):
    before = file_bytes()

    response = client.patch(f"/deliveries/{PENDING_DELIVERY}/status", json={"status": "picked_up"}, headers=as_(ELI))

    assert_error(response, 404)
    assert file_bytes() == before


def test_unknown_order_or_driver_is_404(client, demo):
    free_ready_order()
    assert_error(client.post("/orders/999/delivery", headers=as_(DEV)), 404, "Order 999 not found")
    assert_error(client.post(f"/orders/{READY_ORDER}/delivery", json={"driver_id": 999}, headers=as_(DEV)), 404,
                 "Driver 999 not found")
    assert_error(client.patch("/deliveries/999/driver", json={"driver_id": ELI}, headers=as_(DEV)), 404)


# --- 409: the rules ---


@pytest.mark.parametrize(
    ("make_request", "message"),
    [
        (lambda c: c.post(f"/orders/{PLACED_ORDER}/delivery", headers=as_(DEV)), "can only be created once it is 'ready'"),
        (lambda c: c.post(f"/orders/{READY_ORDER}/delivery", headers=as_(DEV)), "already has an active delivery"),
        (lambda c: c.patch(f"/deliveries/{PENDING_DELIVERY}/driver", json={"driver_id": ANA}, headers=as_(DEV)),
         "not a driver"),
        (lambda c: c.patch(f"/deliveries/{PICKED_UP_DELIVERY}/driver", json={"driver_id": ELI}, headers=as_(DEV)),
         "the driver can only be set while"),
        (lambda c: c.patch(f"/deliveries/{PENDING_DELIVERY}/status", json={"status": "picked_up"}, headers=as_(DEV)),
         "cannot move from 'pending' to 'picked_up'"),
        (lambda c: c.patch(f"/deliveries/{PICKED_UP_DELIVERY}/status", json={"status": "cancelled"}, headers=as_(DEV)),
         "cannot move from 'picked_up' to 'cancelled'"),
    ],
    ids=["order not ready", "second active delivery", "not a driver", "driver after pickup", "skip a step",
         "cancel after pickup"],
)
def test_rule_violations_are_409_and_change_nothing(client, demo, make_request, message):
    before = file_bytes()

    assert_error(make_request(client), 409, message)
    assert file_bytes() == before


# --- 403: the role checks inside the service ---


def test_a_driver_cannot_cancel(client, demo):
    client.patch(f"/deliveries/{PENDING_DELIVERY}/driver", json={"driver_id": ELI}, headers=as_(DEV))
    before = file_bytes()

    response = client.patch(f"/deliveries/{PENDING_DELIVERY}/status", json={"status": "cancelled"}, headers=as_(ELI))

    assert_error(response, 403, "Only a manager")
    assert file_bytes() == before


def test_a_customer_cannot_move_their_own_delivery(client, demo):
    response = client.patch(f"/deliveries/{PICKED_UP_DELIVERY}/status", json={"status": "delivered"}, headers=as_(BEN))

    assert_error(response, 403, "Only a manager or driver")


# --- 422: bodies ---


@pytest.mark.parametrize("body", [{"status": "assigned"}, {"status": "pending"}, {"status": "lost"}, {}])
def test_status_body_only_accepts_the_three_statuses(client, demo, body):
    response = client.patch(f"/deliveries/{PICKED_UP_DELIVERY}/status", json=body, headers=as_(DEV))
    assert response.status_code == 422


def test_unknown_fields_are_rejected(client, demo):
    free_ready_order()
    response = client.post(f"/orders/{READY_ORDER}/delivery", json={"driver_id": ELI, "status": "delivered"},
                           headers=as_(DEV))
    assert response.status_code == 422


# --- OpenAPI ---


@pytest.mark.parametrize("method, path", DELIVERY_ROUTES, ids=[f"{m.upper()} {p}" for m, p in DELIVERY_ROUTES])
def test_openapi_documents_every_delivery_route(method, path):
    operation = app.openapi()["paths"][path][method]

    assert operation["summary"] and operation["description"]
    assert {"401", "403"} <= operation["responses"].keys()
    error_codes = {code for code in operation["responses"] if code.startswith("4") and code != "422"}
    for code in error_codes:
        schema = operation["responses"][code]["content"]["application/json"]["schema"]
        assert schema == {"$ref": "#/components/schemas/ErrorResponse"}, (path, code)


def test_openapi_lists_the_delivery_statuses():
    schemas = app.openapi()["components"]["schemas"]
    assert schemas["Delivery"]["properties"]["status"]["enum"] == [
        "pending", "assigned", "picked_up", "delivered", "cancelled"
    ]
    assert schemas["DeliveryStatusUpdate"]["properties"]["status"]["enum"] == ["picked_up", "delivered", "cancelled"]


def test_deactivated_driver_cannot_use_the_driver_routes(client, demo):
    accounts = json.loads(config.CUSTOMERS_FILE.read_text(encoding="utf-8"))
    for account in accounts:
        if account["id"] == ELI:
            account["is_active"] = False
    config.CUSTOMERS_FILE.write_text(json.dumps(accounts, indent=4), encoding="utf-8")

    assert_error(client.get("/deliveries/mine", headers=as_(ELI)), 403, "deactivated")
    assert client.get("/drivers", headers=as_(DEV)).json() == []
