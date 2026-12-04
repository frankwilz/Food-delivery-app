from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, status

from app.api.dependencies import get_review_service, require_roles
from app.schemas.customer import CUSTOMER
from app.schemas.error import ErrorResponse
from app.schemas.review import ItemRating, ItemReviews, OrderReview, ReviewCreate
from app.services.review_service import ReviewService

router = APIRouter(tags=["Food reviews"])
RestaurantId = Annotated[int, Path(description="The stable identifier of the restaurant.")]
ItemId = Annotated[int, Path(description="The menu item identifier, belonging to this restaurant.")]
OrderId = Annotated[int, Path(description="The identifier of an order owned by the signed-in customer.")]
CUSTOMER_ONLY = {
    401: {"model": ErrorResponse, "description": "Missing, invalid or expired token"},
    403: {"model": ErrorResponse, "description": "Only active customer accounts may access order reviews"},
    404: {"model": ErrorResponse, "description": "Order not found or not owned by this customer"},
}
NOT_FOUND = {404: {"model": ErrorResponse, "description": "Restaurant or menu item not found"}}


@router.get("/restaurants/{restaurant_id}/ratings", response_model=list[ItemRating], responses=NOT_FOUND,
            summary="Food rating summaries for a restaurant's active menu",
            description="Public summary of each active menu item's verified food reviews. An unrated item has a null average and zero count.")
def ratings(restaurant_id: RestaurantId, service: ReviewService = Depends(get_review_service)):
    return service.ratings(restaurant_id)


@router.get("/restaurants/{restaurant_id}/menu/{item_id}/reviews", response_model=ItemReviews,
            responses=NOT_FOUND, summary="Read verified food reviews, newest first",
            description="Public ratings and comments, without customer or order identifiers. The average covers all reviews, independent of pagination.")
def item_reviews(restaurant_id: RestaurantId, item_id: ItemId,
                 offset: Annotated[int, Query(ge=0)] = 0,
                 limit: Annotated[int, Query(ge=1, le=50)] = 20,
                 service: ReviewService = Depends(get_review_service)):
    return service.list_for_item(restaurant_id, item_id, offset, limit)


@router.get("/orders/{order_id}/reviews", response_model=list[OrderReview], responses=CUSTOMER_ONLY,
            summary="Read your reviews for one order",
            description="An active customer may read reviews attached to their own order. Other customers' orders return 404; managers and drivers are refused.")
def order_reviews(order_id: OrderId, account: dict = Depends(require_roles(CUSTOMER)),
                  service: ReviewService = Depends(get_review_service)):
    return service.list_for_order(order_id, account)


@router.post("/orders/{order_id}/reviews", response_model=OrderReview, status_code=status.HTTP_201_CREATED,
             responses={**CUSTOMER_ONLY, 409: {"model": ErrorResponse,
                        "description": "Order is not delivered, or this purchased item already has a review"}},
             summary="Review an item from your delivered order",
             description="One review per order/menu item, even if its purchased quantity exceeds one. Only active customers may submit. Ratings are integers from 1 to 5; optional comments allow up to 1000 characters.")
def create_review(order_id: OrderId, review: ReviewCreate,
                  account: dict = Depends(require_roles(CUSTOMER)),
                  service: ReviewService = Depends(get_review_service)):
    return service.create(order_id, account, review)
