"""Verified food reviews; public responses deliberately omit account and order identifiers."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, StrictInt


class ReviewCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    menu_item_id: int = Field(gt=0)
    rating: StrictInt = Field(ge=1, le=5)
    comment: str = Field(default="", max_length=1000)


class PublicReview(BaseModel):
    id: int
    rating: int
    comment: str
    created_at: datetime


class OrderReview(PublicReview):
    order_id: int
    menu_item_id: int


class StoredReview(OrderReview):
    customer_id: int
    restaurant_id: int


class ItemRating(BaseModel):
    menu_item_id: int
    review_count: int
    average_rating: float | None = Field(description="Mean rounded to two decimals; null with no reviews.")


class ItemReviews(ItemRating):
    reviews: list[PublicReview]

