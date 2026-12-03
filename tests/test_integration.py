import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest
from data_consistency import load_and_check
from fastapi.testclient import TestClient

from app.core import config
from app.core.config import BASE_DIR
from app.main import app


@pytest.fixture
def client(manager_client):
    # Creating and editing restaurants and menus requires a manager (2.5), so these tests sign in as
    # one. Reads are public; tests/test_authorization.py checks the 401 and 403 cases.
    return manager_client


# --- Complete vertical slice (HTTP -> route -> service -> repository -> JSON file) ---


def test_full_restaurant_and_menu_flow(client, tmp_path):
    # Create a restaurant, then find it through search and filters
    restaurant = client.post(
        "/restaurants",
        json={"name": "Kelowna Curry House", "cuisine": "Indian", "address": "55 Pandosy Street", "rating": 4.4},
    )
    assert restaurant.status_code == 201
    restaurant_id = restaurant.json()["id"]
    assert [r["id"] for r in client.get("/restaurants", params={"search": "curry"}).json()] == [restaurant_id]

    # Update it, and read back the change
    assert client.patch(f"/restaurants/{restaurant_id}", json={"is_open": False}).status_code == 200
    assert client.get(f"/restaurants/{restaurant_id}").json()["is_open"] is False

    # Give it a menu, then update an item
    item = client.post(
        f"/restaurants/{restaurant_id}/menu",
        json={"name": "Butter Chicken", "price": 17.5, "category": "Mains"},
    )
    assert item.status_code == 201
    item_id = item.json()["id"]
    assert client.patch(f"/restaurants/{restaurant_id}/menu/{item_id}", json={"price": 18.25}).status_code == 200
    assert client.get(f"/restaurants/{restaurant_id}/menu").json() == [
        {**item.json(), "price": 18.25},
    ]

    # Everything went through the repositories into the (temporary) JSON files
    saved_restaurants = json.loads((tmp_path / "restaurants.json").read_text(encoding="utf-8"))
    saved_items = json.loads((tmp_path / "menu_items.json").read_text(encoding="utf-8"))
    assert any(r["id"] == restaurant_id and r["is_open"] is False for r in saved_restaurants)
    assert any(i["id"] == item_id and i["price"] == 18.25 for i in saved_items)


def test_isolated_data_starts_fresh_for_each_test(client):
    # Runs after the flow test above: its writes must not leak into this test
    assert len(client.get("/restaurants").json()) == 4
    assert len(client.get("/restaurants/1/menu").json()) == 3


# --- Error handling ---


@pytest.fixture
def server_error_client():
    # Return the 500 response instead of re-raising the error inside the test
    return TestClient(app, raise_server_exceptions=False)


def test_corrupt_data_file_returns_json_500(server_error_client, tmp_path):
    (tmp_path / "restaurants.json").write_text("{not valid json", encoding="utf-8")

    response = server_error_client.get("/restaurants")

    assert response.status_code == 500
    assert response.json() == {"detail": "Data storage error"}


def test_missing_data_file_returns_json_500(server_error_client, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RESTAURANTS_FILE", tmp_path / "missing.json")

    response = server_error_client.get("/restaurants/1")

    assert response.status_code == 500
    assert response.json() == {"detail": "Data storage error"}


def test_malformed_json_body_returns_422(client):
    response = client.post("/restaurants", content="{bad", headers={"Content-Type": "application/json"})

    assert response.status_code == 422


def test_unknown_path_returns_json_404(client):
    response = client.get("/no-such-endpoint")

    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}


def test_wrong_method_returns_405(client):
    assert client.delete("/restaurants/1").status_code == 405


# --- API documentation ---


def test_docs_pages_are_served(client):
    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").json()["info"]["title"] == "Food Delivery API"


def test_every_endpoint_is_documented(client):
    paths = client.get("/openapi.json").json()["paths"]

    assert {
        "/health",
        "/restaurants",
        "/restaurants/{restaurant_id}",
        "/restaurants/{restaurant_id}/menu",
        "/restaurants/{restaurant_id}/menu/{item_id}",
    } <= paths.keys()
    for path, operations in paths.items():
        for operation in operations.values():
            assert operation["summary"]
            assert operation["description"]
            for parameter in operation.get("parameters", []):
                if parameter["in"] == "path":
                    assert parameter.get("description"), f"{path}: {parameter['name']} needs a description"
            assert "500" in operation["responses"]
            # Every success response is backed by a response_model (a schema), never a raw dict
            success = next(code for code in operation["responses"] if code.startswith("2"))
            assert "schema" in operation["responses"][success]["content"]["application/json"]
            assert operation["responses"][success]["content"]["application/json"]["schema"]


# --- Persistence across a real server restart ---


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _request(method: str, url: str, body: dict | None = None, token: str | None = None) -> tuple[int, dict | list]:
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def _start_server(data_dir, port: int) -> subprocess.Popen:
    # DATA_DIR points the real app at temporary files, so data/ is never modified
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)],
        cwd=BASE_DIR,
        # A fixed SECRET_KEY, so a token stays valid across the restart (as it would in production)
        env={**os.environ, "DATA_DIR": str(data_dir), "SECRET_KEY": "restart-test-key"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        try:
            if _request("GET", f"http://127.0.0.1:{port}/health")[0] == 200:
                return process
        except OSError:
            time.sleep(0.1)
    process.terminate()
    raise RuntimeError("uvicorn did not start")


def _stop_server(process: subprocess.Popen) -> None:
    process.terminate()
    process.wait(timeout=10)


DATA_FILE_NAMES = (
    "restaurants.json", "menu_items.json", "customers.json", "carts.json", "orders.json", "deliveries.json",
)


def _copy_server_data(tmp_path):
    data_dir = tmp_path / "server-data"
    data_dir.mkdir()
    for file_name in DATA_FILE_NAMES:
        shutil.copy(BASE_DIR / "data" / file_name, data_dir / file_name)
    return data_dir


def test_data_persists_after_server_restart(tmp_path):
    data_dir = _copy_server_data(tmp_path)
    committed = (BASE_DIR / "data" / "restaurants.json").read_text(encoding="utf-8")
    port = _free_port()
    base = f"http://127.0.0.1:{port}"

    server = _start_server(data_dir, port)
    try:
        # Restaurant and menu changes need a manager (2.5)
        manager = {"email": "dev.patel@example.com", "password": "Dev-demo-2026"}
        status, login = _request("POST", f"{base}/auth/login", manager)
        assert status == 200
        token = login["access_token"]
        status, restaurant = _request(
            "POST",
            f"{base}/restaurants",
            {"name": "Restart Diner", "cuisine": "Diner", "address": "1 Reboot Road"},
            token,
        )
        assert status == 201
        status, item = _request(
            "POST",
            f"{base}/restaurants/{restaurant['id']}/menu",
            {"name": "Pancakes", "price": 8.5, "category": "Mains"},
            token,
        )
        assert status == 201
        assert _request("PATCH", f"{base}/restaurants/1", {"is_open": False}, token)[0] == 200
    finally:
        _stop_server(server)

    server = _start_server(data_dir, port)
    try:
        assert _request("GET", f"{base}/restaurants/{restaurant['id']}") == (200, restaurant)
        assert _request("GET", f"{base}/restaurants/{restaurant['id']}/menu/{item['id']}") == (200, item)
        assert _request("GET", f"{base}/restaurants/1")[1]["is_open"] is False
    finally:
        _stop_server(server)

    # The committed representative data was never touched
    assert (BASE_DIR / "data" / "restaurants.json").read_text(encoding="utf-8") == committed


def test_customer_cart_and_order_persist_after_server_restarts(tmp_path):
    """5.2: adapted from Zay Lin Myat's retained restart check in 96d7b74 (PR #86)."""
    data_dir = _copy_server_data(tmp_path)
    committed = {name: (BASE_DIR / "data" / name).read_bytes() for name in DATA_FILE_NAMES}
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    account = {
        "name": "Restart Customer",
        "email": "restart.customer@example.com",
        "password": "restart-demo-password",
        "delivery_address": "99 Persistence Lane, Kelowna",
    }

    server = _start_server(data_dir, port)
    try:
        status, customer = _request("POST", f"{base}/customers", account)
        assert status == 201
        status, login = _request(
            "POST", f"{base}/auth/login", {"email": account["email"], "password": account["password"]}
        )
        assert status == 200
        token = login["access_token"]
        assert _request("POST", f"{base}/cart/items", {"menu_item_id": 1, "quantity": 2}, token)[0] == 200
        status, cart = _request("POST", f"{base}/cart/items", {"menu_item_id": 2, "quantity": 1}, token)
        assert status == 200 and cart["total"] == 43.47
    finally:
        _stop_server(server)

    # A new process must find the registered account and its still-filled cart through DATA_DIR.
    server = _start_server(data_dir, port)
    try:
        assert _request("GET", f"{base}/customers/me", token=token) == (200, customer)
        assert _request("GET", f"{base}/cart", token=token) == (200, cart)
        status, order = _request("POST", f"{base}/checkout", token=token)
        assert status == 201
        assert (order["customer_id"], order["cart_id"], order["total"]) == (customer["id"], cart["id"], 43.47)
        assert order["delivery_address"] == account["delivery_address"]
    finally:
        _stop_server(server)

    # Another new process must find the same saved order and retire the original cart.
    server = _start_server(data_dir, port)
    try:
        assert _request("GET", f"{base}/customers/me", token=token) == (200, customer)
        assert _request("GET", f"{base}/orders/{order['id']}", token=token) == (200, order)
        assert _request("GET", f"{base}/orders", token=token) == (200, [order])
        status, fresh_cart = _request("GET", f"{base}/cart", token=token)
        assert status == 200
        assert fresh_cart["id"] != cart["id"] and fresh_cart["items"] == []
        assert _request("POST", f"{base}/checkout", token=token)[0] == 400
    finally:
        _stop_server(server)

    saved_carts = json.loads((data_dir / "carts.json").read_text(encoding="utf-8"))
    assert next(row for row in saved_carts if row["id"] == cart["id"])["status"] == "checked_out"

    saved = load_and_check(data_dir)
    assert saved["orders"][order["id"]]["cart_id"] == cart["id"]
    assert saved["carts"][cart["id"]]["customer_id"] == customer["id"]
    assert saved["customers"][customer["id"]]["email"] == account["email"]
    assert {name: (BASE_DIR / "data" / name).read_bytes() for name in DATA_FILE_NAMES} == committed
