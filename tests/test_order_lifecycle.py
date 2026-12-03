"""Tests for the order lifecycle (epic 6, #115): status changes, cancelling and manager reads."""

import json

import pytest

from app.core.security import create_access_token
from app.repositories.order_repository import OrderRepository
from app.schemas.order import (
    CANCELLED,
    DELIVERED,
    ORDER_STATUSES,
    OUT_FOR_DELIVERY,
    PLACED,
    PREPARING,
    READY,
    Order,
)
from app.services.order_service import (
    CustomerCannotCancelError,
    InvalidStatusTransitionError,
    NotAManagerStatusError,
    OrderNotFoundError,
    OrderService,
)

ANA_ID, BEN_ID, CHLOE_DEACTIVATED_ID, MANAGER_ID, DRIVER_ID = 1, 2, 3, 4, 5


def auth(account_id: int) -> dict:
    return {"Authorization": f"Bearer {create_access_token(account_id)}"}


ANA, BEN, CHLOE, MANAGER, DRIVER = (auth(i) for i in (ANA_ID, BEN_ID, CHLOE_DEACTIVATED_ID, MANAGER_ID, DRIVER_ID))

# The checkout snapshot: none of these may change after the order is saved
SNAPSHOT_FIELDS = (
    "id",
    "customer_id",
    "cart_id",
    "restaurant_id",
    "items",
    "subtotal",
    "total",
    "delivery_address",
    "created_at",
)


def order_record(order_id: int = 1, status: str = PLACED, customer_id: int = ANA_ID, **changes) -> dict:
    return {
        "id": order_id,
        "customer_id": customer_id,
        "cart_id": order_id,
        "restaurant_id": 1,
        "items": [
            {"menu_item_id": 1, "name": "Pepperoni Pizza", "unit_price": 16.99, "quantity": 2, "line_total": 33.98}
        ],
        "subtotal": 33.98,
        "total": 33.98,
        "delivery_address": "1 Demo Street",
        "status": status,
        "created_at": f"2026-12-01T12:00:{order_id:02d}+00:00",
        **changes,
    }


def write_orders(tmp_path, orders: list[dict]) -> None:
    (tmp_path / "orders.json").write_text(json.dumps(orders, indent=4), encoding="utf-8")


def saved_orders(tmp_path) -> list[dict]:
    return json.loads((tmp_path / "orders.json").read_text(encoding="utf-8"))


def orders_bytes(tmp_path) -> bytes:
    return (tmp_path / "orders.json").read_bytes()


@pytest.fixture
def service(tmp_path):
    return OrderService(OrderRepository(tmp_path / "orders.json"))


# --- 6.2 (#117): a manager advances an order's status ---


@pytest.mark.parametrize("current, new", [(PLACED, PREPARING), (PREPARING, READY)])
def test_manager_moves_an_order_along_an_allowed_transition(client, tmp_path, current, new):
    write_orders(tmp_path, [order_record(status=current)])
    response = client.patch("/orders/1/status", json={"status": new}, headers=MANAGER)
    assert response.status_code == 200
    assert response.json()["status"] == new
    assert response.json()["updated_at"] is not None
    assert saved_orders(tmp_path)[0]["status"] == new


def test_manager_takes_an_order_from_placed_to_ready_in_two_steps(client, tmp_path):
    write_orders(tmp_path, [order_record()])
    for status in (PREPARING, READY):
        assert client.patch("/orders/1/status", json={"status": status}, headers=MANAGER).status_code == 200
    assert saved_orders(tmp_path)[0]["status"] == READY


@pytest.mark.parametrize(
    "current, new",
    [
        (PLACED, READY),  # skips preparing
        (PREPARING, PREPARING),  # same status
        (READY, PREPARING),  # backwards
        (READY, READY),
        (OUT_FOR_DELIVERY, READY),
        (DELIVERED, PREPARING),  # final
        (CANCELLED, PREPARING),  # final
        (CANCELLED, READY),
    ],
)
def test_invalid_transition_returns_409_and_leaves_the_file_unchanged(client, tmp_path, current, new):
    write_orders(tmp_path, [order_record(status=current)])
    before = orders_bytes(tmp_path)
    response = client.patch("/orders/1/status", json={"status": new}, headers=MANAGER)
    assert response.status_code == 409
    assert f"from '{current}' to '{new}'" in response.json()["detail"]
    assert orders_bytes(tmp_path) == before


@pytest.mark.parametrize("status", [PLACED, OUT_FOR_DELIVERY, DELIVERED, CANCELLED, "shipped", ""])
def test_statuses_a_manager_does_not_set_here_are_422(client, tmp_path, status):
    # cancelled has its own endpoint; out_for_delivery and delivered belong to the delivery workflow
    write_orders(tmp_path, [order_record(status=PREPARING)])
    before = orders_bytes(tmp_path)
    response = client.patch("/orders/1/status", json={"status": status}, headers=MANAGER)
    assert response.status_code == 422
    assert orders_bytes(tmp_path) == before


@pytest.mark.parametrize("body", [{}, {"status": PREPARING, "total": 0}, {"status": PREPARING, "items": []}])
def test_body_with_missing_or_extra_fields_is_422(client, tmp_path, body):
    write_orders(tmp_path, [order_record()])
    before = orders_bytes(tmp_path)
    assert client.patch("/orders/1/status", json=body, headers=MANAGER).status_code == 422
    assert orders_bytes(tmp_path) == before


def test_status_change_leaves_the_snapshot_byte_for_byte_unchanged(client, tmp_path):
    write_orders(tmp_path, [order_record(), order_record(2, customer_id=BEN_ID)])
    before = saved_orders(tmp_path)
    client.patch("/orders/1/status", json={"status": PREPARING}, headers=MANAGER)
    after = saved_orders(tmp_path)
    for field in SNAPSHOT_FIELDS:
        assert json.dumps(after[0][field]) == json.dumps(before[0][field])
    assert set(after[0]) == set(before[0]) | {"updated_at"}
    assert after[1] == before[1]  # other orders are untouched


def test_customer_gets_403_and_nothing_changes(client, tmp_path):
    write_orders(tmp_path, [order_record()])
    before = orders_bytes(tmp_path)
    for headers in (ANA, DRIVER, CHLOE):
        assert client.patch("/orders/1/status", json={"status": PREPARING}, headers=headers).status_code == 403
    assert orders_bytes(tmp_path) == before


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer not-a-token"}])
def test_unauthenticated_caller_gets_401(client, tmp_path, headers):
    write_orders(tmp_path, [order_record()])
    response = client.patch("/orders/1/status", json={"status": PREPARING}, headers=headers)
    assert response.status_code == 401
    assert "detail" in response.json()


def test_missing_order_is_404(client):
    response = client.patch("/orders/99/status", json={"status": PREPARING}, headers=MANAGER)
    assert response.status_code == 404
    assert response.json() == {"detail": "Order 99 not found"}


def test_service_refuses_statuses_that_are_not_set_by_a_manager(service, tmp_path):
    write_orders(tmp_path, [order_record(status=READY)])
    for status in (CANCELLED, OUT_FOR_DELIVERY, DELIVERED):
        with pytest.raises(NotAManagerStatusError):
            service.change_status(1, status)
    assert saved_orders(tmp_path)[0]["status"] == READY


def test_service_change_status_uses_the_transition_table(service, tmp_path):
    write_orders(tmp_path, [order_record()])
    assert service.change_status(1, PREPARING)["status"] == PREPARING
    with pytest.raises(InvalidStatusTransitionError):
        service.change_status(1, PREPARING)
    with pytest.raises(OrderNotFoundError):
        service.change_status(99, PREPARING)


def test_repository_update_status_changes_only_status_and_time(tmp_path):
    write_orders(tmp_path, [order_record()])
    repository = OrderRepository(tmp_path / "orders.json")
    updated = repository.update_status(1, PREPARING, "2026-12-02T09:00:00+00:00")
    assert updated == {**order_record(), "status": PREPARING, "updated_at": "2026-12-02T09:00:00+00:00"}
    assert saved_orders(tmp_path) == [updated]
    assert repository.update_status(99, PREPARING, "2026-12-02T09:00:00+00:00") is None


def test_changed_order_is_still_a_valid_order_and_m2_orders_still_load(client, tmp_path):
    write_orders(tmp_path, [order_record()])
    client.patch("/orders/1/status", json={"status": PREPARING}, headers=MANAGER)
    Order.model_validate(saved_orders(tmp_path)[0])
    Order.model_validate(order_record())  # no updated_at: an M2 order
    assert Order.model_validate(order_record()).updated_at is None


def test_openapi_documents_the_status_route():
    from app.main import app

    operation = app.openapi()["paths"]["/orders/{order_id}/status"]["patch"]
    assert {"200", "401", "403", "404", "409", "422"} <= set(operation["responses"])
    body = operation["requestBody"]["content"]["application/json"]["schema"]["$ref"].split("/")[-1]
    assert app.openapi()["components"]["schemas"][body]["properties"]["status"]["enum"] == [PREPARING, READY]
    assert set(ORDER_STATUSES) >= {PREPARING, READY}


# --- 6.3 (#118): cancel eligible orders ---


def test_customer_cancels_their_own_placed_order(client, tmp_path):
    write_orders(tmp_path, [order_record()])
    response = client.post("/orders/1/cancel", headers=ANA)
    assert response.status_code == 200
    assert response.json()["status"] == CANCELLED
    assert saved_orders(tmp_path)[0]["status"] == CANCELLED


def test_cancelled_order_is_still_returned_afterwards(client, tmp_path):
    write_orders(tmp_path, [order_record()])
    client.post("/orders/1/cancel", headers=ANA)
    one = client.get("/orders/1", headers=ANA)
    assert one.status_code == 200 and one.json()["status"] == CANCELLED
    assert [order["status"] for order in client.get("/orders", headers=ANA).json()] == [CANCELLED]


def test_cancelling_keeps_the_snapshot(client, tmp_path):
    write_orders(tmp_path, [order_record()])
    before = saved_orders(tmp_path)[0]
    client.post("/orders/1/cancel", headers=ANA)
    after = saved_orders(tmp_path)[0]
    assert {field: after[field] for field in SNAPSHOT_FIELDS} == {field: before[field] for field in SNAPSHOT_FIELDS}


@pytest.mark.parametrize("status", [PREPARING, READY, OUT_FOR_DELIVERY, DELIVERED, CANCELLED])
def test_customer_cannot_cancel_once_the_order_is_past_placed(client, tmp_path, status):
    write_orders(tmp_path, [order_record(status=status)])
    before = orders_bytes(tmp_path)
    response = client.post("/orders/1/cancel", headers=ANA)
    assert response.status_code == 409
    assert f"'{status}'" in response.json()["detail"]
    assert orders_bytes(tmp_path) == before


@pytest.mark.parametrize("status", [PLACED, PREPARING])
def test_manager_cancels_a_placed_or_preparing_order(client, tmp_path, status):
    write_orders(tmp_path, [order_record(status=status)])
    response = client.post("/orders/1/cancel", headers=MANAGER)
    assert response.status_code == 200
    assert response.json()["status"] == CANCELLED


@pytest.mark.parametrize("status", [READY, OUT_FOR_DELIVERY, DELIVERED, CANCELLED])
def test_manager_cannot_cancel_a_ready_or_later_order(client, tmp_path, status):
    write_orders(tmp_path, [order_record(status=status)])
    before = orders_bytes(tmp_path)
    response = client.post("/orders/1/cancel", headers=MANAGER)
    assert response.status_code == 409
    assert f"from '{status}' to '{CANCELLED}'" in response.json()["detail"]
    assert orders_bytes(tmp_path) == before


def test_customer_cannot_cancel_another_customers_order(client, tmp_path):
    write_orders(tmp_path, [order_record(customer_id=BEN_ID)])
    before = orders_bytes(tmp_path)
    response = client.post("/orders/1/cancel", headers=ANA)
    # 404, the same as reading another customer's order, so ids are not revealed
    assert response.status_code == 404
    assert response.json() == {"detail": "Order 1 not found"}
    assert orders_bytes(tmp_path) == before


def test_missing_order_cannot_be_cancelled(client):
    assert client.post("/orders/99/cancel", headers=ANA).status_code == 404
    assert client.post("/orders/99/cancel", headers=MANAGER).status_code == 404


def test_driver_and_deactivated_customer_get_403(client, tmp_path):
    write_orders(tmp_path, [order_record(), order_record(2, customer_id=CHLOE_DEACTIVATED_ID)])
    before = orders_bytes(tmp_path)
    assert client.post("/orders/1/cancel", headers=DRIVER).status_code == 403
    assert client.post("/orders/2/cancel", headers=CHLOE).status_code == 403
    assert orders_bytes(tmp_path) == before


def test_cancel_without_a_token_is_401(client, tmp_path):
    write_orders(tmp_path, [order_record()])
    assert client.post("/orders/1/cancel").status_code == 401


def test_a_cancelled_order_cannot_be_moved_again(client, tmp_path):
    write_orders(tmp_path, [order_record()])
    client.post("/orders/1/cancel", headers=ANA)
    assert client.patch("/orders/1/status", json={"status": PREPARING}, headers=MANAGER).status_code == 409


def test_cancel_after_a_checkout_through_the_api(client, tmp_path):
    assert client.post("/cart/items", json={"menu_item_id": 1, "quantity": 1}, headers=ANA).status_code == 200
    order = client.post("/checkout", headers=ANA).json()
    response = client.post(f"/orders/{order['id']}/cancel", headers=ANA)
    assert response.status_code == 200
    assert {**response.json(), "status": PLACED, "updated_at": None} == order


def test_service_cancel(service, tmp_path):
    write_orders(tmp_path, [order_record(), order_record(2, status=PREPARING)])
    customer = {"id": ANA_ID, "role": "customer"}
    manager = {"id": MANAGER_ID, "role": "manager"}
    assert service.cancel(customer, 1)["status"] == CANCELLED
    with pytest.raises(CustomerCannotCancelError):
        service.cancel(customer, 2)
    assert service.cancel(manager, 2)["status"] == CANCELLED


def test_openapi_documents_the_cancel_route():
    from app.main import app

    operation = app.openapi()["paths"]["/orders/{order_id}/cancel"]["post"]
    assert {"200", "401", "403", "404", "409"} <= set(operation["responses"])


# --- 6.4 (#119): order retrieval for order management ---


def three_orders(tmp_path) -> None:
    write_orders(
        tmp_path,
        [
            order_record(1, status=PLACED),
            order_record(2, status=PREPARING, customer_id=BEN_ID),
            order_record(3, status=PLACED, customer_id=BEN_ID),
        ],
    )


def test_manager_lists_every_order_newest_first(client, tmp_path):
    three_orders(tmp_path)
    response = client.get("/orders/all", headers=MANAGER)
    assert response.status_code == 200
    assert [order["id"] for order in response.json()] == [3, 2, 1]


@pytest.mark.parametrize("status, ids", [(PLACED, [3, 1]), (PREPARING, [2]), (DELIVERED, [])])
def test_manager_filters_by_status(client, tmp_path, status, ids):
    three_orders(tmp_path)
    response = client.get("/orders/all", params={"status": status}, headers=MANAGER)
    assert response.status_code == 200
    assert [order["id"] for order in response.json()] == ids


def test_unknown_status_filter_is_422(client, tmp_path):
    three_orders(tmp_path)
    assert client.get("/orders/all", params={"status": "shipped"}, headers=MANAGER).status_code == 422


def test_manager_list_is_empty_without_orders(client):
    assert client.get("/orders/all", headers=MANAGER).json() == []


def test_list_follows_status_changes(client, tmp_path):
    three_orders(tmp_path)
    client.patch("/orders/1/status", json={"status": PREPARING}, headers=MANAGER)
    ids = [order["id"] for order in client.get("/orders/all", params={"status": PREPARING}, headers=MANAGER).json()]
    assert ids == [2, 1]


@pytest.mark.parametrize("headers, status", [(ANA, 403), (DRIVER, 403), (CHLOE, 403), ({}, 401)])
def test_only_managers_list_every_order(client, tmp_path, headers, status):
    three_orders(tmp_path)
    assert client.get("/orders/all", headers=headers).status_code == status


def test_manager_reads_any_single_order(client, tmp_path):
    three_orders(tmp_path)
    for order_id in (1, 2, 3):
        response = client.get(f"/orders/{order_id}", headers=MANAGER)
        assert response.status_code == 200
        assert response.json()["id"] == order_id
    assert client.get("/orders/99", headers=MANAGER).status_code == 404


def test_customer_routes_still_return_only_the_callers_orders(client, tmp_path):
    three_orders(tmp_path)
    assert [order["id"] for order in client.get("/orders", headers=ANA).json()] == [1]
    assert [order["id"] for order in client.get("/orders", headers=BEN).json()] == [3, 2]
    assert client.get("/orders/2", headers=ANA).status_code == 404
    assert client.get("/orders/1", headers=BEN).status_code == 404
    assert client.get("/orders/1", headers=DRIVER).status_code == 404
    # A manager's own list is still only their own orders (none)
    assert client.get("/orders", headers=MANAGER).json() == []


def test_reads_change_nothing(client, tmp_path):
    three_orders(tmp_path)
    before = orders_bytes(tmp_path)
    client.get("/orders/all", headers=MANAGER)
    client.get("/orders/1", headers=MANAGER)
    assert orders_bytes(tmp_path) == before


def test_service_list_all_and_get_for_account(service, tmp_path):
    three_orders(tmp_path)
    assert [order["id"] for order in service.list_all()] == [3, 2, 1]
    assert [order["id"] for order in service.list_all(PLACED)] == [3, 1]
    assert service.get_for_account({"id": MANAGER_ID, "role": "manager"}, 2)["id"] == 2
    with pytest.raises(OrderNotFoundError):
        service.get_for_account({"id": ANA_ID, "role": "customer"}, 2)


def test_openapi_documents_the_manager_reads():
    from app.main import app

    schema = app.openapi()
    operation = schema["paths"]["/orders/all"]["get"]
    assert {"200", "401", "403"} <= set(operation["responses"])
    status_param = next(param for param in operation["parameters"] if param["name"] == "status")
    assert status_param["required"] is False
    assert operation["responses"]["200"]["content"]["application/json"]["schema"]["items"]["$ref"].endswith("/Order")
    assert "manager" in schema["paths"]["/orders/{order_id}"]["get"]["description"]


# --- 6.6 (#121): transitions end to end, and historical integrity ---


def checkout(client, headers, items: dict[int, int]) -> dict:
    """Place a real order through the API: add each menu item, then check out."""
    for menu_item_id, quantity in items.items():
        response = client.post("/cart/items", json={"menu_item_id": menu_item_id, "quantity": quantity}, headers=headers)
        assert response.status_code == 200
    response = client.post("/checkout", headers=headers)
    assert response.status_code == 201
    return response.json()


def test_every_manager_move_succeeds_through_the_api(client):
    order = checkout(client, ANA, {1: 1})
    for status in (PREPARING, READY):
        response = client.patch(f"/orders/{order['id']}/status", json={"status": status}, headers=MANAGER)
        assert response.status_code == 200 and response.json()["status"] == status
    assert client.get(f"/orders/{order['id']}", headers=ANA).json()["status"] == READY


@pytest.mark.parametrize(
    "steps, who",
    [([], ANA), ([], MANAGER), ([PREPARING], MANAGER)],
    ids=["customer-placed", "manager-placed", "manager-preparing"],
)
def test_every_allowed_cancel_succeeds_through_the_api(client, steps, who):
    order = checkout(client, ANA, {1: 1})
    for status in steps:
        client.patch(f"/orders/{order['id']}/status", json={"status": status}, headers=MANAGER)
    response = client.post(f"/orders/{order['id']}/cancel", headers=who)
    assert response.status_code == 200 and response.json()["status"] == CANCELLED


@pytest.mark.parametrize(
    "steps, request_args",
    [
        ([], ("patch", "/status", {"status": READY})),  # skip preparing
        ([PREPARING, READY], ("patch", "/status", {"status": PREPARING})),  # backwards
        ([PREPARING, READY], ("post", "/cancel", None)),  # too late to cancel
        ([PREPARING], ("post", "/cancel", "customer")),  # too late for the customer
    ],
    ids=["skip-a-step", "backwards", "cancel-ready", "customer-cancel-preparing"],
)
def test_representative_invalid_moves_are_rejected_through_the_api(client, tmp_path, steps, request_args):
    order = checkout(client, ANA, {1: 1})
    for status in steps:
        client.patch(f"/orders/{order['id']}/status", json={"status": status}, headers=MANAGER)
    method, suffix, body = request_args
    before = orders_bytes(tmp_path)
    headers = ANA if body == "customer" else MANAGER
    kwargs = {"json": body} if isinstance(body, dict) else {}
    response = getattr(client, method)(f"/orders/{order['id']}{suffix}", headers=headers, **kwargs)
    assert response.status_code == 409
    assert orders_bytes(tmp_path) == before


def history_after_changes(client, tmp_path) -> tuple[list[dict], list[dict]]:
    """Ana's orders before and after the menu, restaurant and profile all change.

    Order 1 was delivered (the delivery workflow is epic 7, so it is written directly); order 2 is
    placed through the API and then cancelled.
    """
    # cart_id 100: not the id of the cart Ana is about to fill, so checkout sees a fresh cart
    write_orders(tmp_path, [order_record(1, status=DELIVERED, cart_id=100, updated_at="2026-12-01T13:00:00+00:00")])
    cancelled = checkout(client, ANA, {1: 2, 2: 1})
    assert client.post(f"/orders/{cancelled['id']}/cancel", headers=ANA).status_code == 200
    before = client.get("/orders", headers=ANA).json()

    # Everything an order refers to changes afterwards
    assert client.patch("/restaurants/1/menu/1", json={"price": 99.99, "name": "Renamed Pizza"}, headers=MANAGER).status_code == 200
    assert client.delete("/restaurants/1/menu/2", headers=MANAGER).status_code == 200  # item deactivated
    assert client.patch("/restaurants/1", json={"name": "New Owner Pizza", "is_open": False}, headers=MANAGER).status_code == 200
    assert client.patch("/customers/me", json={"delivery_address": "500 New Street"}, headers=ANA).status_code == 200

    return before, client.get("/orders", headers=ANA).json()


def test_delivered_and_cancelled_orders_keep_their_history(client, tmp_path):
    before, after = history_after_changes(client, tmp_path)
    assert {order["status"] for order in after} == {DELIVERED, CANCELLED}
    # Items, names, prices, totals, address and status: all exactly as they were
    assert after == before


def test_history_keeps_the_original_items_prices_address_and_total(client, tmp_path):
    _, after = history_after_changes(client, tmp_path)
    cancelled = next(order for order in after if order["status"] == CANCELLED)
    assert [(line["name"], line["unit_price"], line["quantity"]) for line in cancelled["items"]] == [
        ("Pepperoni Pizza", 16.99, 2),
        ("Caesar Salad", 9.49, 1),
    ]
    assert cancelled["total"] == 43.47
    assert cancelled["delivery_address"] != "500 New Street"
    delivered = next(order for order in after if order["status"] == DELIVERED)
    assert (delivered["items"][0]["name"], delivered["total"], delivered["delivery_address"]) == (
        "Pepperoni Pizza",
        33.98,
        "1 Demo Street",
    )


def test_manager_view_of_history_is_unchanged_too(client, tmp_path):
    before, _ = history_after_changes(client, tmp_path)
    by_id = {order["id"]: order for order in client.get("/orders/all", headers=MANAGER).json()}
    assert [by_id[order["id"]] for order in before] == before


def test_a_status_change_after_a_price_change_keeps_the_checkout_price(client):
    order = checkout(client, ANA, {1: 1})
    client.patch("/restaurants/1/menu/1", json={"price": 50}, headers=MANAGER)
    moved = client.patch(f"/orders/{order['id']}/status", json={"status": PREPARING}, headers=MANAGER).json()
    assert (moved["items"], moved["total"]) == (order["items"], order["total"])
