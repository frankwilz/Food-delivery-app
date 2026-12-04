import json

import pytest
from fastapi.testclient import TestClient

from app.core import config
from app.core.security import create_access_token
from app.main import app


def auth(account=1):
    return {"Authorization": "Bearer " + create_access_token(account)}


def delivered_order(client):
    added = client.post("/cart/items", headers=auth(), json={"menu_item_id": 1, "quantity": 2})
    assert added.status_code == 200, added.json()
    order = client.post("/checkout", headers=auth()).json()
    path = f"/orders/{order['id']}"
    for status in ("preparing", "ready"):
        assert client.patch(path + "/status", headers=auth(4), json={"status": status}).status_code == 200
    delivery = client.post(path + "/delivery", headers=auth(4), json={"driver_id": 5})
    assert delivery.status_code == 201, delivery.json()
    for status in ("picked_up", "delivered"):
        moved = client.patch(f"/deliveries/{delivery.json()['id']}/status", headers=auth(5), json={"status": status})
        assert moved.status_code == 200, moved.json()
    return path


def test_real_checkout_delivery_review_and_public_read_preserve_order(client):
    path = delivered_order(client)
    before = config.ORDERS_FILE.read_bytes()
    body = {"menu_item_id": 1, "rating": 4, "comment": "<script>alert('x')</script>"}
    created = client.post(path + "/reviews", headers=auth(), json=body)
    assert created.status_code == 201, created.json()
    record = created.json()
    assert set(record) == {"id", "order_id", "menu_item_id", "rating", "comment", "created_at"}
    assert client.get(path + "/reviews", headers=auth()).json() == [record]
    assert client.post(path + "/reviews", headers=auth(), json=body).status_code == 409
    public = client.get("/restaurants/1/menu/1/reviews").json()
    assert public["review_count"] == 1 and public["average_rating"] == 4
    assert set(public["reviews"][0]) == {"id", "rating", "comment", "created_at"}
    assert public["reviews"][0]["comment"] == body["comment"]  # Frontend renders as text.
    assert client.get("/restaurants/1/ratings").json()[0]["review_count"] == 1
    assert config.ORDERS_FILE.read_bytes() == before
    # A fresh application client reads the same persistent review, without seeded review data.
    with TestClient(app) as reopened:
        assert reopened.get(path + "/reviews", headers=auth()).json() == [record]


@pytest.mark.parametrize("account,expected", [(None, 401), (2, 404), (3, 403), (4, 403), (5, 403)])
def test_order_review_access_refuses_other_accounts_without_writes(client, account, expected):
    path = delivered_order(client)
    headers = auth(account) if account else {}
    before = {p.name: p.read_bytes() for p in config.ORDERS_FILE.parent.glob("*.json")}
    for method in ("GET", "POST"):
        response = client.request(method, path + "/reviews", headers=headers,
                                  **({"json": {"menu_item_id": 1, "rating": 5}} if method == "POST" else {}))
        assert response.status_code == expected, response.json()
    assert {p.name: p.read_bytes() for p in config.ORDERS_FILE.parent.glob("*.json")} == before


@pytest.mark.parametrize("body", [
    {"rating": 0}, {"rating": 6}, {"rating": 2.5}, {"rating": True}, {"rating": "5"},
    {"rating": 4, "comment": "x" * 1001}, {"rating": 4, "customer_id": 2},
])
def test_invalid_review_body_is_422_without_writes(client, body):
    path = delivered_order(client)
    result = client.post(path + "/reviews", headers=auth(), json={"menu_item_id": 1, **body})
    assert result.status_code == 422
    assert not config.REVIEWS_FILE.exists()


def test_empty_store_missing_item_and_page_bounds(client):
    page = client.get("/restaurants/1/menu/1/reviews").json()
    assert page == {"menu_item_id": 1, "review_count": 0, "average_rating": None, "reviews": []}
    assert not config.REVIEWS_FILE.exists()
    for url in ("/restaurants/999/ratings", "/restaurants/2/menu/1/reviews"):
        assert client.get(url).status_code == 404
    for query in ("offset=-1", "limit=0", "limit=51"):
        assert client.get("/restaurants/1/menu/1/reviews?" + query).status_code == 422


def test_review_write_error_is_standard_500_and_retry_can_succeed(client, monkeypatch):
    path = delivered_order(client)
    from app.repositories.review_repository import ReviewRepository
    original = ReviewRepository.save
    def fail(*args):
        raise OSError("disk full")
    monkeypatch.setattr(ReviewRepository, "save", fail)
    response = client.post(path + "/reviews", headers=auth(), json={"menu_item_id": 1, "rating": 5})
    assert response.status_code == 500 and response.json() == {"detail": "Data storage error"}
    assert not config.REVIEWS_FILE.exists()
    monkeypatch.setattr(ReviewRepository, "save", original)
    assert client.post(path + "/reviews", headers=auth(), json={"menu_item_id": 1, "rating": 5}).status_code == 201


def test_purchased_item_can_be_reviewed_after_menu_deactivation(client):
    path = delivered_order(client)
    assert client.delete("/restaurants/1/menu/1", headers=auth(4)).status_code == 200
    response = client.post(path + "/reviews", headers=auth(), json={"menu_item_id": 1, "rating": 3})
    assert response.status_code == 201
    assert client.get("/restaurants/1/menu/1/reviews").json()["average_rating"] == 3
