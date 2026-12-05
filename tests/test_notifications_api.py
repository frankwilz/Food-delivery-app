"""The notification endpoints: each signed-in account reads and marks only its own notifications.

401/403 for every route (missing token, deactivated account) is also covered by
tests/test_authorization_audit.py through the README route table.
"""

import pytest

from app.core import config
from app.core.security import create_access_token
from app.main import app
from app.repositories.notification_repository import NotificationRepository

BEN, ANA, MANAGER, DRIVER, DEACTIVATED = 2, 1, 4, 5, 3


def auth(account_id: int) -> dict:
    return {"Authorization": f"Bearer {create_access_token(account_id)}"}


def notify(*records: tuple) -> list[dict]:
    """Save notifications given as (recipient, order_id, created_at, is_read)."""
    return NotificationRepository(config.NOTIFICATIONS_FILE).create_many([
        {"recipient_id": recipient, "type": "order_placed", "message": f"Your order #{order} has been placed.",
         "order_id": order, "delivery_id": None, "created_at": created_at, "is_read": is_read}
        for recipient, order, created_at, is_read in records
    ])


@pytest.fixture
def seeded():
    return notify(
        (BEN, 1, "2026-12-04T10:00:00+00:00", False),
        (BEN, 2, "2026-12-04T12:00:00+00:00", False),
        (BEN, 3, "2026-12-04T11:00:00+00:00", True),
        (ANA, 4, "2026-12-04T13:00:00+00:00", False),
        (DRIVER, 5, "2026-12-04T09:00:00+00:00", False),
    )


def test_list_is_newest_first_and_only_the_callers(client, seeded):
    response = client.get("/notifications", headers=auth(BEN))
    assert response.status_code == 200
    body = response.json()
    assert [n["order_id"] for n in body] == [2, 3, 1]
    assert {n["recipient_id"] for n in body} == {BEN}
    assert set(body[0]) == {"id", "recipient_id", "type", "message", "order_id", "delivery_id", "created_at", "is_read"}
    assert [n["order_id"] for n in client.get("/notifications", headers=auth(DRIVER)).json()] == [5]
    assert client.get("/notifications", headers=auth(MANAGER)).json() == []


def test_unread_filter_and_limit(client, seeded):
    assert [n["order_id"] for n in client.get("/notifications?unread=true", headers=auth(BEN)).json()] == [2, 1]
    assert [n["order_id"] for n in client.get("/notifications?limit=1", headers=auth(BEN)).json()] == [2]
    for query in ("limit=0", "limit=101", "unread=maybe"):
        assert client.get("/notifications?" + query, headers=auth(BEN)).status_code == 422


def test_unread_count_follows_mark_read_and_read_all(client, seeded):
    assert client.get("/notifications/unread-count", headers=auth(BEN)).json() == {"unread": 2}
    first = seeded[0]["id"]

    marked = client.patch(f"/notifications/{first}/read", headers=auth(BEN))
    assert marked.status_code == 200
    assert marked.json()["id"] == first and marked.json()["is_read"] is True
    assert client.get("/notifications/unread-count", headers=auth(BEN)).json() == {"unread": 1}
    # Marking it again is harmless
    assert client.patch(f"/notifications/{first}/read", headers=auth(BEN)).status_code == 200

    assert client.post("/notifications/read-all", headers=auth(BEN)).json() == {"marked_read": 1}
    assert client.get("/notifications/unread-count", headers=auth(BEN)).json() == {"unread": 0}
    assert client.post("/notifications/read-all", headers=auth(BEN)).json() == {"marked_read": 0}
    # Other accounts' notifications are untouched
    assert client.get("/notifications/unread-count", headers=auth(ANA)).json() == {"unread": 1}


@pytest.mark.parametrize("which", ["another account's", "missing"])
def test_mark_read_of_another_accounts_or_missing_notification_is_404(client, seeded, which):
    notification_id = seeded[3]["id"] if which == "another account's" else 999
    before = config.NOTIFICATIONS_FILE.read_bytes()
    response = client.patch(f"/notifications/{notification_id}/read", headers=auth(BEN))
    assert response.status_code == 404
    assert response.json() == {"detail": f"Notification {notification_id} not found"}
    assert config.NOTIFICATIONS_FILE.read_bytes() == before


def test_missing_file_reads_as_empty_and_is_not_created(client):
    config.NOTIFICATIONS_FILE.unlink()
    assert client.get("/notifications", headers=auth(BEN)).json() == []
    assert client.get("/notifications/unread-count", headers=auth(BEN)).json() == {"unread": 0}
    assert client.post("/notifications/read-all", headers=auth(BEN)).json() == {"marked_read": 0}
    assert client.patch("/notifications/1/read", headers=auth(BEN)).status_code == 404
    assert not config.NOTIFICATIONS_FILE.exists()


@pytest.mark.parametrize("method,path", [
    ("GET", "/notifications"), ("GET", "/notifications/unread-count"),
    ("PATCH", "/notifications/1/read"), ("POST", "/notifications/read-all"),
])
def test_signed_in_only(client, seeded, method, path):
    assert client.request(method, path).status_code == 401
    assert client.request(method, path, headers=auth(DEACTIVATED)).status_code == 403


def test_storage_error_is_the_standard_500(client, seeded):
    config.NOTIFICATIONS_FILE.write_text("broken", encoding="utf-8")
    response = client.get("/notifications", headers=auth(BEN))
    assert response.status_code == 500
    assert response.json() == {"detail": "Data storage error"}


def test_openapi_documents_the_four_operations():
    paths = app.openapi()["paths"]
    assert paths["/notifications"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]["items"] == {
        "$ref": "#/components/schemas/Notification"
    }
    assert "404" in paths["/notifications/{notification_id}/read"]["patch"]["responses"]
    assert set(paths["/notifications/unread-count"]) == {"get"}
    assert set(paths["/notifications/read-all"]) == {"post"}
    schemas = app.openapi()["components"]["schemas"]
    assert set(schemas["Notification"]["properties"]["type"]["enum"]) >= {"order_placed", "delivery_reassigned"}
