from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from app.api.dependencies import get_current_customer, get_notification_service
from app.schemas.error import ErrorResponse
from app.schemas.notification import DEFAULT_LIMIT, MAX_LIMIT, MarkAllReadResult, Notification, UnreadCount
from app.services.notification_service import NotificationService

router = APIRouter(tags=["notifications"])

SIGNED_IN = {
    401: {"model": ErrorResponse, "description": "The token is missing, invalid or expired"},
    403: {"model": ErrorResponse, "description": "The account has been deactivated"},
}


@router.get(
    "/notifications",
    response_model=list[Notification],
    summary="List my notifications",
    description=(
        "The signed-in account's notifications about its orders and deliveries, newest first. "
        "Other accounts' notifications are never included. Pass `unread=true` for only the unread ones."
    ),
    responses=SIGNED_IN,
)
def list_notifications(
    unread: Annotated[bool, Query(description="Only unread notifications.")] = False,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT, description="The most notifications to return.")] = DEFAULT_LIMIT,
    account: dict = Depends(get_current_customer),
    service: NotificationService = Depends(get_notification_service),
):
    return service.list_for(account, unread_only=unread, limit=limit)


@router.get(
    "/notifications/unread-count",
    response_model=UnreadCount,
    summary="Count my unread notifications",
    description="How many of the signed-in account's notifications are unread. The frontend polls this for the bell.",
    responses=SIGNED_IN,
)
def unread_count(
    account: dict = Depends(get_current_customer),
    service: NotificationService = Depends(get_notification_service),
):
    return {"unread": service.unread_count(account)}


@router.patch(
    "/notifications/{notification_id}/read",
    response_model=Notification,
    summary="Mark one notification read",
    description=(
        "Marks one of the signed-in account's notifications read and returns it. Marking it again changes "
        "nothing. A notification that does not exist and one that belongs to another account both return 404."
    ),
    responses={**SIGNED_IN, 404: {"model": ErrorResponse, "description": "No such notification for this account"}},
)
def mark_read(
    notification_id: Annotated[int, Path(description="The identifier of one of the caller's notifications.")],
    account: dict = Depends(get_current_customer),
    service: NotificationService = Depends(get_notification_service),
):
    return service.mark_read(account, notification_id)


@router.post(
    "/notifications/read-all",
    response_model=MarkAllReadResult,
    summary="Mark all my notifications read",
    description="Marks every unread notification of the signed-in account read, and says how many changed.",
    responses=SIGNED_IN,
)
def mark_all_read(
    account: dict = Depends(get_current_customer),
    service: NotificationService = Depends(get_notification_service),
):
    return {"marked_read": service.mark_all_read(account)}
