from app.core.errors import NotFoundError
from app.repositories.json_repository import transaction
from app.repositories.notification_repository import NotificationRepository
from app.schemas.notification import DEFAULT_LIMIT
from app.services.order_service import newest_first


class NotificationNotFoundError(NotFoundError):
    def __init__(self, notification_id: int):
        super().__init__(f"Notification {notification_id} not found")


class NotificationService:
    """Reading and marking the signed-in account's own notifications.

    Notifications are created by `app/services/notifier.py` when an order or delivery changes,
    never through this service. Each account only ever sees its own: another account's
    notification is reported as not found (404), so the response does not reveal which ids exist.
    """

    def __init__(self, notification_repository: NotificationRepository):
        self.notification_repository = notification_repository

    def list_for(self, account: dict, unread_only: bool = False, limit: int = DEFAULT_LIMIT) -> list[dict]:
        """The account's notifications, newest first, optionally only the unread ones."""
        notifications = self.notification_repository.get_for_recipient(account["id"])
        if unread_only:
            notifications = [notification for notification in notifications if not notification["is_read"]]
        return newest_first(notifications)[:limit]

    def unread_count(self, account: dict) -> int:
        return sum(
            not notification["is_read"]
            for notification in self.notification_repository.get_for_recipient(account["id"])
        )

    def mark_read(self, account: dict, notification_id: int) -> dict:
        """Mark one of the account's notifications read. Marking it again changes nothing."""
        # The ownership check and the write are one step
        with transaction(self.notification_repository):
            notification = self.notification_repository.get_by_id(notification_id)
            if notification is None or notification["recipient_id"] != account["id"]:
                raise NotificationNotFoundError(notification_id)
            return self.notification_repository.mark_read(notification_id)

    def mark_all_read(self, account: dict) -> int:
        """Mark every unread notification of the account read, and return how many changed."""
        return self.notification_repository.mark_all_read(account["id"])
