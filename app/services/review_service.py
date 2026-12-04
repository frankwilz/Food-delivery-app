from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.repositories.json_repository import transaction
from app.repositories.order_repository import OrderRepository
from app.repositories.review_repository import ReviewRepository
from app.schemas.customer import CUSTOMER
from app.schemas.order import DELIVERED
from app.schemas.review import ReviewCreate
from app.services.menu_service import MenuService


class ReviewService:
    def __init__(self, reviews: ReviewRepository, orders: OrderRepository, menu: MenuService):
        self.reviews, self.orders, self.menu = reviews, orders, menu

    @staticmethod
    def _require_customer(account: dict) -> None:
        if account["role"] != CUSTOMER:
            raise ForbiddenError("Only customers may review purchased food")

    def _own_order(self, order_id: int, account: dict) -> dict:
        self._require_customer(account)
        order = self.orders.get_by_id(order_id)
        if order is None or order["customer_id"] != account["id"]:
            raise NotFoundError("Order not found")
        return order

    def list_for_order(self, order_id: int, account: dict) -> list[dict]:
        self._own_order(order_id, account)
        return [r for r in self.reviews.get_all() if r["order_id"] == order_id]

    def create(self, order_id: int, account: dict, review: ReviewCreate) -> dict:
        # Purchase verification and duplicate detection stay true until the single-file write.
        with transaction(self.orders, self.reviews):
            order = self._own_order(order_id, account)
            if order["status"] != DELIVERED:
                raise ConflictError("Food can be reviewed after the order is delivered")
            if not any(line["menu_item_id"] == review.menu_item_id for line in order["items"]):
                raise NotFoundError("This item was not purchased in this order")
            if any(r["order_id"] == order_id and r["menu_item_id"] == review.menu_item_id
                   for r in self.reviews.get_all()):
                raise ConflictError("This purchased item already has a review")
            return self.reviews.create({
                **review.model_dump(), "order_id": order_id, "customer_id": account["id"],
                "restaurant_id": order["restaurant_id"], "created_at": datetime.now(timezone.utc).isoformat(),
            })

    @staticmethod
    def _summary(item_id: int, reviews: list[dict]) -> dict:
        count = len(reviews)
        mean = (Decimal(sum(r["rating"] for r in reviews)) / count).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP) if count else None
        return {"menu_item_id": item_id, "review_count": count,
                "average_rating": float(mean) if mean is not None else None}

    def ratings(self, restaurant_id: int) -> list[dict]:
        items = self.menu.list_menu_items(restaurant_id)
        grouped = {item["id"]: [] for item in items}
        for review in self.reviews.get_all():
            if review["restaurant_id"] == restaurant_id and review["menu_item_id"] in grouped:
                grouped[review["menu_item_id"]].append(review)
        return [self._summary(item_id, records) for item_id, records in grouped.items()]

    def list_for_item(self, restaurant_id: int, item_id: int, offset: int, limit: int) -> dict:
        self.menu.get_menu_item(restaurant_id, item_id)
        reviews = [r for r in self.reviews.get_all()
                   if r["restaurant_id"] == restaurant_id and r["menu_item_id"] == item_id]
        reviews.sort(key=lambda r: (r["created_at"], r["id"]), reverse=True)
        return {**self._summary(item_id, reviews), "reviews": reviews[offset:offset + limit]}

