import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from pydantic import ValidationError

from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.repositories.menu_item_repository import MenuItemRepository
from app.repositories.order_repository import OrderRepository
from app.repositories.restaurant_repository import RestaurantRepository
from app.repositories.review_repository import ReviewRepository
from app.schemas.review import ReviewCreate, StoredReview
from app.services.menu_service import MenuService
from app.services.review_service import ReviewService

ACCOUNT = {"id": 1, "role": "customer"}


@pytest.fixture
def service(tmp_path):
    from app.core import config

    orders = OrderRepository(config.ORDERS_FILE)
    orders.save([{"id": 1, "customer_id": 1, "restaurant_id": 1, "status": "delivered",
                  "items": [{"menu_item_id": 1}, {"menu_item_id": 2}]}])
    return ReviewService(ReviewRepository(tmp_path / "reviews.json"), orders,
                         MenuService(MenuItemRepository(config.MENU_ITEMS_FILE),
                                     RestaurantRepository(config.RESTAURANTS_FILE)))


def review(item=1, rating=5, comment="Tasty"):
    return ReviewCreate(menu_item_id=item, rating=rating, comment=comment)


@pytest.mark.parametrize("rating", [0, 6, 2.5, True, "5", None])
def test_rating_must_be_an_integer_one_to_five(rating):
    with pytest.raises(ValidationError):
        review(rating=rating)


def test_comment_limit_and_server_controlled_fields():
    assert review(comment="  Good food  ").comment == "Good food"
    for body in [{"comment": "x" * 1001}, {"customer_id": 2}, {"created_at": "yesterday"}]:
        with pytest.raises(ValidationError):
            ReviewCreate(menu_item_id=1, rating=5, **body)


def test_old_volume_read_is_empty_without_writes_and_first_review_persists(service):
    assert service.reviews.get_all() == []
    assert not service.reviews.file_path.exists()
    record = service.create(1, ACCOUNT, review())
    assert StoredReview.model_validate(record).rating == 5
    assert ReviewRepository(service.reviews.file_path).get_all() == [record]


@pytest.mark.parametrize("status", ["placed", "preparing", "ready", "out_for_delivery", "cancelled"])
def test_only_delivered_orders_qualify_without_changing_storage(service, status):
    service.orders.update_status(1, status, "2026-12-04T12:00:00Z")
    before = service.orders.file_path.read_bytes()
    with pytest.raises(ConflictError, match="after.*delivered"):
        service.create(1, ACCOUNT, review())
    assert service.orders.file_path.read_bytes() == before
    assert not service.reviews.file_path.exists()


def test_ownership_role_and_purchase_checks(service):
    for account in [{"id": 2, "role": "customer"}, ACCOUNT]:
        with pytest.raises(NotFoundError):
            service.create(999 if account == ACCOUNT else 1, account, review())
    for role in ["manager", "driver"]:
        with pytest.raises(ForbiddenError):
            service.create(1, {"id": 1, "role": role}, review())
    with pytest.raises(NotFoundError, match="not purchased"):
        service.create(1, ACCOUNT, review(item=4))
    assert not service.reviews.file_path.exists()


def test_one_review_per_order_item_but_repeat_purchases_are_allowed(service):
    service.create(1, ACCOUNT, review())
    with pytest.raises(ConflictError, match="already"):
        service.create(1, ACCOUNT, review())
    service.create(1, ACCOUNT, review(item=2))
    orders = service.orders.get_all()
    service.orders.save([*orders, {**orders[0], "id": 2}])
    service.create(2, ACCOUNT, review())
    assert len(service.list_for_order(1, ACCOUNT)) == 2
    assert len(service.reviews.get_all()) == 3


def test_concurrent_duplicates_get_one_saved_review(service):
    def submit(_):
        try:
            return service.create(1, ACCOUNT, review())["id"]
        except ConflictError:
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(submit, range(12)))
    assert results.count(1) == 1
    assert len(service.reviews.get_all()) == 1


def test_summaries_pagination_and_unknown_item(service):
    assert service.ratings(1)[0] == {"menu_item_id": 1, "review_count": 0, "average_rating": None}
    first = service.create(1, ACCOUNT, review(rating=5))
    orders = service.orders.get_all()
    service.orders.save([*orders, {**orders[0], "id": 2}])
    second = service.create(2, ACCOUNT, review(rating=2))
    page = service.list_for_item(1, 1, offset=1, limit=1)
    assert page == {"menu_item_id": 1, "review_count": 2, "average_rating": 3.5, "reviews": [first]}
    assert service.list_for_item(1, 1, 0, 1)["reviews"] == [second]
    assert service.ratings(1)[0]["average_rating"] == 3.5
    with pytest.raises(NotFoundError):
        service.list_for_item(2, 1, 0, 20)


def test_atomic_save_failure_keeps_existing_reviews_and_order_unchanged(service, monkeypatch):
    service.create(1, ACCOUNT, review())
    before = service.reviews.file_path.read_bytes(), service.orders.file_path.read_bytes()
    def fail(*args):
        raise OSError("disk full")
    monkeypatch.setattr("app.repositories.json_repository.os.replace", fail)
    with pytest.raises(OSError):
        service.create(1, ACCOUNT, review(item=2))
    assert (service.reviews.file_path.read_bytes(), service.orders.file_path.read_bytes()) == before
    assert not list(service.reviews.file_path.parent.glob("*.tmp"))


def test_corrupt_store_is_not_silently_replaced(service):
    service.reviews.file_path.write_text("broken", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        service.create(1, ACCOUNT, review())
    assert service.reviews.file_path.read_text() == "broken"
