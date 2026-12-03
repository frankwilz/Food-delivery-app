"""Tests for 6.1 (#116): the order statuses and the one table of allowed transitions."""

import itertools
import json
import re

import pytest

from app.core import config
from app.core.config import BASE_DIR
from app.core.errors import ConflictError
from app.core.security import create_access_token
from app.main import app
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
    FINAL_STATUSES,
    ORDER_TRANSITIONS,
    InvalidStatusTransitionError,
    allowed_next_statuses,
    check_transition,
)

# The agreed lifecycle, written out by hand so a change to the table has to change this test too
EXPECTED_MOVES = {
    (PLACED, PREPARING),
    (PLACED, CANCELLED),
    (PREPARING, READY),
    (PREPARING, CANCELLED),
    (READY, OUT_FOR_DELIVERY),
    (OUT_FOR_DELIVERY, DELIVERED),
}
ALL_PAIRS = set(itertools.product(ORDER_STATUSES, repeat=2))


def test_statuses_are_in_lifecycle_order():
    assert ORDER_STATUSES == ("placed", "preparing", "ready", "out_for_delivery", "delivered", "cancelled")


def test_table_covers_exactly_the_order_statuses():
    assert set(ORDER_TRANSITIONS) == set(ORDER_STATUSES)
    for following in ORDER_TRANSITIONS.values():
        assert set(following) <= set(ORDER_STATUSES)


def test_table_allows_exactly_the_agreed_moves():
    table_moves = {(current, new) for current, following in ORDER_TRANSITIONS.items() for new in following}
    assert table_moves == EXPECTED_MOVES


@pytest.mark.parametrize("current, new", sorted(EXPECTED_MOVES))
def test_every_allowed_move_passes(current, new):
    check_transition(current, new)  # does not raise


@pytest.mark.parametrize("current, new", sorted(ALL_PAIRS - EXPECTED_MOVES))
def test_every_other_move_is_refused_with_409(current, new):
    with pytest.raises(InvalidStatusTransitionError) as error:
        check_transition(current, new)
    # A ConflictError, so app/main.py turns it into 409 like the other domain errors
    assert isinstance(error.value, ConflictError)
    assert current in str(error.value) and new in str(error.value)


def test_staying_in_the_same_status_is_not_a_move():
    for status in ORDER_STATUSES:
        with pytest.raises(InvalidStatusTransitionError):
            check_transition(status, status)


def test_delivered_and_cancelled_are_final():
    assert FINAL_STATUSES == {DELIVERED, CANCELLED}
    for status in FINAL_STATUSES:
        assert allowed_next_statuses(status) == ()
        assert "final status" in str(InvalidStatusTransitionError(status, PLACED))


def test_an_order_can_only_be_cancelled_before_it_is_ready():
    cancellable = {status for status in ORDER_STATUSES if CANCELLED in allowed_next_statuses(status)}
    assert cancellable == {PLACED, PREPARING}


def test_every_status_is_reachable_from_placed():
    reached, frontier = {PLACED}, [PLACED]
    while frontier:
        for new in allowed_next_statuses(frontier.pop()):
            if new not in reached:
                reached.add(new)
                frontier.append(new)
    assert reached == set(ORDER_STATUSES)


def test_the_error_message_lists_the_allowed_moves():
    message = str(InvalidStatusTransitionError(PLACED, DELIVERED))
    assert message == "An order cannot move from 'placed' to 'delivered' (allowed next: preparing, cancelled)"


@pytest.mark.parametrize("current, new", [("shipped", PLACED), (PLACED, "shipped"), ("", PLACED)])
def test_unknown_statuses_are_rejected(current, new):
    with pytest.raises((ValueError, InvalidStatusTransitionError)):
        check_transition(current, new)


def test_unknown_current_status_raises_value_error():
    with pytest.raises(ValueError, match="Unknown order status"):
        allowed_next_statuses("shipped")


# --- The Order model and existing data ---


def order_record(status: str) -> dict:
    return {
        "id": 1,
        "customer_id": 1,
        "cart_id": 1,
        "restaurant_id": 1,
        "items": [{"menu_item_id": 1, "name": "Pepperoni Pizza", "unit_price": 16.99, "quantity": 1, "line_total": 16.99}],
        "subtotal": 16.99,
        "total": 16.99,
        "delivery_address": "1 Demo Street",
        "status": status,
        "created_at": "2026-11-01T12:00:00+00:00",
    }


@pytest.mark.parametrize("status", ORDER_STATUSES)
def test_order_model_accepts_every_status(status):
    assert Order.model_validate(order_record(status)).status == status


def test_order_model_rejects_an_unknown_status():
    with pytest.raises(ValueError):
        Order.model_validate(order_record("shipped"))


def test_committed_orders_still_load():
    orders = {order["id"]: order for order in json.loads((BASE_DIR / "data" / "orders.json").read_text(encoding="utf-8"))}
    assert orders, "the representative data has saved orders"
    for order in orders.values():
        Order.model_validate(order)
    # The two orders saved in M2, before statuses existed, are still `placed` and still load
    assert (orders[1]["status"], orders[2]["status"]) == (PLACED, PLACED)


def test_saved_placed_orders_are_still_returned_by_the_api(client):
    config.ORDERS_FILE.write_text(json.dumps([order_record(PLACED)]), encoding="utf-8")
    response = client.get("/orders/1", headers={"Authorization": f"Bearer {create_access_token(1)}"})
    assert response.status_code == 200
    assert response.json()["status"] == PLACED


def test_new_orders_start_as_placed(client):
    headers = {"Authorization": f"Bearer {create_access_token(1)}"}
    assert client.post("/cart/items", json={"menu_item_id": 1, "quantity": 1}, headers=headers).status_code == 200
    response = client.post("/checkout", headers=headers)
    assert response.status_code == 201
    assert response.json()["status"] == PLACED


def test_openapi_lists_every_status_for_orders():
    schema = app.openapi()["components"]["schemas"]["Order"]["properties"]["status"]
    assert schema["enum"] == list(ORDER_STATUSES)


# --- One place for status names ---

STATUS_STRING = re.compile(r"""["'](%s)["']""" % "|".join(ORDER_STATUSES))


def test_no_status_string_is_written_outside_the_order_schema():
    # Every other module must use the names (PLACED, DELIVERED, ...) from app/schemas/order.py
    offenders = []
    for path in (BASE_DIR / "app").rglob("*.py"):
        if path == BASE_DIR / "app" / "schemas" / "order.py":
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if STATUS_STRING.search(line):
                offenders.append(f"{path.relative_to(BASE_DIR)}:{number}: {line.strip()}")
    assert offenders == []
