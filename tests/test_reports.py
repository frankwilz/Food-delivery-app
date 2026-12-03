"""Tests for 8.2 (#124) and 8.5 (#127), the report calculations in ReportService, and for
8.3 (#125), the report endpoints.

The orders below are written into the test's own copy of data/orders.json (see conftest.py), so
the committed data is never touched. They cover delivered, cancelled and in-progress orders across
four restaurants, a revenue tie, quantity ties and an item renamed between two orders.
"""

import json
from decimal import ROUND_HALF_UP, Decimal

import pytest

from app.core.security import create_access_token
from app.repositories.order_repository import OrderRepository
from app.repositories.restaurant_repository import RestaurantRepository
from app.schemas.order import ORDER_STATUSES
from app.services.report_service import ReportService


def order(order_id: int, restaurant_id: int, status: str, day: int, *lines: tuple) -> dict:
    """An order snapshot as checkout saves it. Each line is (menu_item_id, name, unit_price, quantity)."""
    items = []
    for menu_item_id, name, unit_price, quantity in lines:
        line_total = (Decimal(str(unit_price)) * quantity).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        items.append(
            {
                "menu_item_id": menu_item_id,
                "name": name,
                "unit_price": unit_price,
                "quantity": quantity,
                "line_total": float(line_total),
            }
        )
    total = float(sum(Decimal(str(line["line_total"])) for line in items))
    return {
        "id": order_id,
        "customer_id": 2,
        "cart_id": order_id,
        "restaurant_id": restaurant_id,
        "items": items,
        "subtotal": total,
        "total": total,
        "delivery_address": "3333 University Way, Kelowna",
        "status": status,
        "created_at": f"2026-11-{day:02d}T12:00:00+00:00",
    }


ORDERS = [
    order(1, 1, "delivered", 1, (1, "Pepperoni Pizza", 16.99, 1), (2, "Caesar Salad", 9.49, 2)),  # 35.97
    # 10.10 + 20.20 is 30.299999999999997 as floats, but exactly 30.30 as Decimals
    order(2, 2, "delivered", 2, (4, "Crunchwrap Supreme", 10.10, 1)),
    order(3, 2, "delivered", 3, (5, "Cinnamon Twists", 10.10, 2)),
    # Restaurants 4 and 3 tie at 12.50; 4 comes first in the file, but 3 must come first in the report
    order(4, 4, "delivered", 4, (6, "Margherita Pizza", 12.50, 1)),
    order(5, 3, "delivered", 5, (8, "Salmon Roll", 6.25, 2)),
    order(6, 1, "cancelled", 6, (1, "Pepperoni Pizza", 16.99, 5)),  # never counts
    order(7, 1, "preparing", 7, (1, "Pepperoni Pizza", 16.99, 2)),
    order(8, 1, "out_for_delivery", 8, (2, "Caesar Salad Bowl", 9.99, 1)),  # item 2, renamed since order 1
    order(9, 2, "placed", 9, (4, "Crunchwrap Supreme", 6.49, 1)),
]


def write_orders(tmp_path, orders: list[dict]) -> None:
    (tmp_path / "orders.json").write_text(json.dumps(orders, indent=4), encoding="utf-8")


def report_service(tmp_path) -> ReportService:
    return ReportService(OrderRepository(tmp_path / "orders.json"), RestaurantRepository(tmp_path / "restaurants.json"))


def data_files(tmp_path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted(tmp_path.glob("*.json"))}


@pytest.fixture
def service(tmp_path) -> ReportService:
    write_orders(tmp_path, ORDERS)
    return report_service(tmp_path)


# --- Revenue by restaurant ---


def test_revenue_counts_only_delivered_orders(service):
    revenue = {row["restaurant_id"]: row for row in service.revenue_by_restaurant()}

    # Restaurant 1 also has a cancelled order (84.95), one being prepared (33.98) and one out for delivery
    assert revenue[1]["revenue"] == Decimal("35.97")
    assert revenue[1]["delivered_orders"] == 1
    # Restaurant 2's placed order (6.49) is not revenue yet
    assert revenue[2]["revenue"] == Decimal("30.30")
    assert revenue[2]["delivered_orders"] == 2


def test_revenue_is_an_exact_decimal_with_two_places(service):
    rows = service.revenue_by_restaurant()

    assert all(isinstance(row["revenue"], Decimal) for row in rows)
    assert [str(row["revenue"]) for row in rows] == ["35.97", "30.30", "12.50", "12.50"]


def test_revenue_is_sorted_by_amount_then_restaurant_id(service):
    rows = service.revenue_by_restaurant()

    assert [(row["restaurant_id"], row["restaurant_name"]) for row in rows] == [
        (1, "Boston Pizza"),
        (2, "Taco Bell"),
        (3, "Okanagan Sushi"),  # ties with restaurant 4 at 12.50: the smaller id first
        (4, "Lakeside Pizzeria"),
    ]


def test_revenue_leaves_out_restaurants_with_only_cancelled_or_unfinished_orders(tmp_path):
    write_orders(tmp_path, [order(1, 1, "cancelled", 1, (1, "Pepperoni Pizza", 16.99, 1)),
                            order(2, 2, "ready", 2, (4, "Crunchwrap Supreme", 6.49, 1))])

    assert report_service(tmp_path).revenue_by_restaurant() == []


def test_revenue_for_a_restaurant_no_longer_on_file_has_no_name(tmp_path):
    write_orders(tmp_path, [order(1, 99, "delivered", 1, (1, "Pepperoni Pizza", 16.99, 1))])

    assert report_service(tmp_path).revenue_by_restaurant() == [
        {"restaurant_id": 99, "restaurant_name": None, "delivered_orders": 1, "revenue": Decimal("16.99")}
    ]


# --- Top items ---


def test_top_items_exclude_cancelled_orders_but_count_unfinished_ones(service):
    quantities = {row["menu_item_id"]: row["quantity"] for row in service.top_items()}

    # Pepperoni: 1 delivered + 2 being prepared; the cancelled order's 5 are not counted
    assert quantities[1] == 3
    # Crunchwrap: 1 delivered + 1 just placed
    assert quantities[4] == 2


def test_top_items_are_sorted_by_quantity_then_item_id(service):
    rows = service.top_items()

    assert [(row["menu_item_id"], row["quantity"]) for row in rows] == [
        (1, 3), (2, 3),  # tie at 3
        (4, 2), (5, 2), (8, 2),  # tie at 2
        (6, 1),
    ]


def test_top_items_use_the_snapshot_name_and_restaurant(service):
    rows = {row["menu_item_id"]: row for row in service.top_items()}

    # Item 2 was renamed between orders 1 and 8: the newest snapshot's name is shown
    assert rows[2] == {"menu_item_id": 2, "name": "Caesar Salad Bowl", "restaurant_id": 1, "quantity": 3}
    # Items 6 and 8 are not in menu_items.json at all (as if removed), and still report from their snapshots
    assert rows[8] == {"menu_item_id": 8, "name": "Salmon Roll", "restaurant_id": 3, "quantity": 2}
    assert rows[6]["name"] == "Margherita Pizza"


# --- Order counts by status ---


def test_order_counts_include_every_status_with_zeros(service):
    counts = {row["status"]: row["count"] for row in service.orders_by_status()}

    assert counts == {
        "placed": 1,
        "preparing": 1,
        "ready": 0,
        "out_for_delivery": 1,
        "delivered": 5,
        "cancelled": 1,
    }


def test_order_counts_are_sorted_by_count_then_status(service):
    rows = service.orders_by_status()

    assert [row["status"] for row in rows] == [
        "delivered",
        "cancelled", "out_for_delivery", "placed", "preparing",  # tie at 1, alphabetical
        "ready",
    ]


def test_order_counts_ignore_a_status_that_is_not_in_the_list(tmp_path):
    write_orders(tmp_path, [order(1, 1, "lost", 1, (1, "Pepperoni Pizza", 16.99, 1))])

    rows = report_service(tmp_path).orders_by_status()

    assert {row["status"] for row in rows} == set(ORDER_STATUSES)
    assert sum(row["count"] for row in rows) == 0


# --- Empty data and read-only ---


def test_empty_data_returns_empty_lists_and_zero_counts(tmp_path):
    # conftest.py starts every test with an empty orders.json
    service = report_service(tmp_path)

    assert service.revenue_by_restaurant() == []
    assert service.top_items() == []
    assert service.orders_by_status() == [{"status": status, "count": 0} for status in sorted(ORDER_STATUSES)]


def test_reports_do_not_change_any_data_file(service, tmp_path):
    before = data_files(tmp_path)

    service.revenue_by_restaurant()
    service.top_items()
    service.orders_by_status()

    assert data_files(tmp_path) == before


# --- GET /reports/... (8.3, #125) ---

ANA_ID, CHLOE_DEACTIVATED_ID, MANAGER_ID, DRIVER_ID = 1, 3, 4, 5
REPORT_PATHS = ["/reports/revenue-by-restaurant", "/reports/top-items", "/reports/orders-by-status"]


def auth(customer_id: int) -> dict:
    return {"Authorization": f"Bearer {create_access_token(customer_id)}"}


@pytest.fixture
def seeded(tmp_path):
    write_orders(tmp_path, ORDERS)


@pytest.mark.parametrize("path", REPORT_PATHS)
def test_reports_return_401_without_a_token(client, seeded, path):
    response = client.get(path)

    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize("path", REPORT_PATHS)
def test_reports_return_401_for_an_invalid_token(client, path):
    assert client.get(path, headers={"Authorization": "Bearer not-a-token"}).status_code == 401


@pytest.mark.parametrize("path", REPORT_PATHS)
@pytest.mark.parametrize("account_id", [ANA_ID, DRIVER_ID], ids=["customer", "driver"])
def test_reports_return_403_for_customers_and_drivers(client, seeded, path, account_id):
    response = client.get(path, headers=auth(account_id))

    assert response.status_code == 403
    assert response.json() == {"detail": "Only a manager can do this"}


@pytest.mark.parametrize("path", REPORT_PATHS)
def test_reports_return_403_for_a_deactivated_account(client, path):
    assert client.get(path, headers=auth(CHLOE_DEACTIVATED_ID)).status_code == 403


def test_manager_gets_revenue_by_restaurant_with_money_as_strings(client, seeded):
    response = client.get("/reports/revenue-by-restaurant", headers=auth(MANAGER_ID))

    assert response.status_code == 200
    assert response.json() == [
        {"restaurant_id": 1, "restaurant_name": "Boston Pizza", "delivered_orders": 1, "revenue": "35.97"},
        {"restaurant_id": 2, "restaurant_name": "Taco Bell", "delivered_orders": 2, "revenue": "30.30"},
        {"restaurant_id": 3, "restaurant_name": "Okanagan Sushi", "delivered_orders": 1, "revenue": "12.50"},
        {"restaurant_id": 4, "restaurant_name": "Lakeside Pizzeria", "delivered_orders": 1, "revenue": "12.50"},
    ]


def test_manager_gets_top_items(client, seeded):
    response = client.get("/reports/top-items", headers=auth(MANAGER_ID))

    assert response.status_code == 200
    assert response.json()[:2] == [
        {"menu_item_id": 1, "name": "Pepperoni Pizza", "restaurant_id": 1, "quantity": 3},
        {"menu_item_id": 2, "name": "Caesar Salad Bowl", "restaurant_id": 1, "quantity": 3},
    ]
    assert [row["menu_item_id"] for row in response.json()] == [1, 2, 4, 5, 8, 6]


def test_manager_gets_orders_by_status(client, seeded):
    response = client.get("/reports/orders-by-status", headers=auth(MANAGER_ID))

    assert response.status_code == 200
    assert response.json() == [
        {"status": "delivered", "count": 5},
        {"status": "cancelled", "count": 1},
        {"status": "out_for_delivery", "count": 1},
        {"status": "placed", "count": 1},
        {"status": "preparing", "count": 1},
        {"status": "ready", "count": 0},
    ]


def test_manager_gets_empty_reports_on_empty_data(client):
    # conftest.py starts every test with an empty orders.json
    headers = auth(MANAGER_ID)

    assert client.get("/reports/revenue-by-restaurant", headers=headers).json() == []
    assert client.get("/reports/top-items", headers=headers).json() == []
    statuses = client.get("/reports/orders-by-status", headers=headers)
    assert statuses.status_code == 200
    assert statuses.json() == [{"status": status, "count": 0} for status in sorted(ORDER_STATUSES)]


def test_report_endpoints_do_not_change_any_data_file(client, seeded, tmp_path):
    before = data_files(tmp_path)

    for path in REPORT_PATHS:
        for headers in (None, auth(ANA_ID), auth(MANAGER_ID)):
            client.get(path, headers=headers)

    assert data_files(tmp_path) == before


@pytest.mark.parametrize(
    "path, schema",
    [
        ("/reports/revenue-by-restaurant", "RestaurantRevenue"),
        ("/reports/top-items", "TopItem"),
        ("/reports/orders-by-status", "StatusCount"),
    ],
)
def test_openapi_documents_each_report(client, path, schema):
    spec = client.get("/openapi.json").json()
    responses = spec["paths"][path]["get"]["responses"]

    assert {"200", "401", "403"} <= responses.keys()
    assert responses["200"]["content"]["application/json"]["schema"]["items"] == {"$ref": f"#/components/schemas/{schema}"}
    for status in ("401", "403"):
        assert responses[status]["content"]["application/json"]["schema"] == {"$ref": "#/components/schemas/ErrorResponse"}
    assert schema in spec["components"]["schemas"]
