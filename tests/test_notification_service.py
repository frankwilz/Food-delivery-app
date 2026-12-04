"""Notification storage and reading: NotificationRepository and NotificationService."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.core import config
from app.repositories.notification_repository import NotificationRepository
from app.schemas.notification import NEW_ORDER, ORDER_PLACED, ORDER_PREPARING, Notification
from app.services.notification_service import NotificationNotFoundError, NotificationService

CUSTOMER = {"id": 2, "role": "customer"}
OTHER = {"id": 1, "role": "customer"}
MANAGER = {"id": 4, "role": "manager"}


def record(recipient_id=2, type_=ORDER_PLACED, order_id=1, created_at="2026-12-04T10:00:00+00:00", **extra):
    return {
        "recipient_id": recipient_id,
        "type": type_,
        "message": f"Your order #{order_id} has been placed.",
        "order_id": order_id,
        "delivery_id": None,
        "created_at": created_at,
        "is_read": False,
        **extra,
    }


@pytest.fixture
def repository() -> NotificationRepository:
    return NotificationRepository(config.NOTIFICATIONS_FILE)


@pytest.fixture
def service(repository) -> NotificationService:
    return NotificationService(repository)


def test_seed_file_is_empty_and_valid():
    assert json.loads((config.BASE_DIR / "data" / "notifications.json").read_text(encoding="utf-8")) == []


def test_missing_file_reads_as_empty_without_writing(service, repository):
    repository.file_path.unlink()
    assert service.list_for(CUSTOMER) == []
    assert service.unread_count(CUSTOMER) == 0
    assert service.mark_all_read(CUSTOMER) == 0
    assert not repository.file_path.exists()
    # The first notification creates the file
    created = repository.create_many([record()])
    assert [n["id"] for n in created] == [1]
    assert NotificationRepository(repository.file_path).get_all() == created


def test_create_many_saves_every_recipient_once_with_new_ids(repository):
    repository.create_many([record()])
    created = repository.create_many([record(recipient_id=2), record(recipient_id=4, type_=NEW_ORDER)])
    assert [n["id"] for n in created] == [2, 3]
    assert repository.create_many([]) == []
    for notification in repository.get_all():
        Notification.model_validate(notification)


def test_list_is_newest_first_only_own_and_filters_unread(service, repository):
    repository.create_many([
        record(order_id=1, created_at="2026-12-04T10:00:00+00:00"),
        record(order_id=2, created_at="2026-12-04T12:00:00+00:00"),
        record(recipient_id=1, order_id=3, created_at="2026-12-04T13:00:00+00:00"),
        record(order_id=4, created_at="2026-12-04T11:00:00+00:00", is_read=True),
    ])
    assert [n["order_id"] for n in service.list_for(CUSTOMER)] == [2, 4, 1]
    assert [n["order_id"] for n in service.list_for(CUSTOMER, unread_only=True)] == [2, 1]
    assert [n["order_id"] for n in service.list_for(CUSTOMER, limit=1)] == [2]
    assert [n["order_id"] for n in service.list_for(OTHER)] == [3]
    assert service.list_for(MANAGER) == []


def test_same_time_is_ordered_by_newest_id(service, repository):
    repository.create_many([record(order_id=1), record(order_id=2)])
    assert [n["order_id"] for n in service.list_for(CUSTOMER)] == [2, 1]


def test_unread_count_and_mark_read(service, repository):
    first, second = repository.create_many([record(order_id=1), record(order_id=2)])
    assert service.unread_count(CUSTOMER) == 2
    marked = service.mark_read(CUSTOMER, first["id"])
    assert marked["is_read"] is True
    assert service.unread_count(CUSTOMER) == 1
    # Marking it again is harmless and writes nothing
    before = repository.file_path.read_bytes()
    assert service.mark_read(CUSTOMER, first["id"])["is_read"] is True
    assert repository.file_path.read_bytes() == before


@pytest.mark.parametrize("notification_id", [1, 999])
def test_mark_read_of_another_account_or_missing_id_is_not_found(service, repository, notification_id):
    repository.create_many([record(recipient_id=1)])
    before = repository.file_path.read_bytes()
    with pytest.raises(NotificationNotFoundError, match=f"Notification {notification_id} not found"):
        service.mark_read(CUSTOMER, notification_id)
    assert repository.file_path.read_bytes() == before


def test_mark_all_read_only_changes_the_callers(service, repository):
    repository.create_many([record(), record(order_id=2), record(recipient_id=1), record(order_id=3, is_read=True)])
    assert service.mark_all_read(CUSTOMER) == 2
    assert service.unread_count(CUSTOMER) == 0
    assert service.unread_count(OTHER) == 1
    before = repository.file_path.read_bytes()
    assert service.mark_all_read(CUSTOMER) == 0
    assert repository.file_path.read_bytes() == before


def test_concurrent_creates_keep_every_record_with_unique_ids(repository):
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda i: repository.create_many([record(order_id=i), record(recipient_id=4, order_id=i)]),
                      range(20)))
    ids = [n["id"] for n in repository.get_all()]
    assert len(ids) == 40 and len(set(ids)) == 40


def test_mark_all_read_alongside_creates_loses_neither_change(repository):
    repository.create_many([record(order_id=i) for i in range(10)])

    def work(i):
        if i % 2:
            repository.create_many([record(recipient_id=1, order_id=100 + i)])
        else:
            repository.mark_all_read(2)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(work, range(20)))
    notifications = repository.get_all()
    assert len(notifications) == 20
    assert all(n["is_read"] for n in notifications if n["recipient_id"] == 2)
    assert sum(n["recipient_id"] == 1 and not n["is_read"] for n in notifications) == 10
