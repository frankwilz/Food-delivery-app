from app.repositories.json_repository import JsonRepository


class NotificationRepository(JsonRepository):
    """The only code allowed to read or write data/notifications.json.

    Notifications are only appended and marked read, never deleted, so next_id (max + 1) never
    reuses an id. Every change holds the file's lock for its whole read-modify-write.
    """

    def load(self) -> list[dict]:
        # Volumes created before notifications existed have no file. That means no notifications;
        # the first one creates it, so reads never write and no volume reset is needed.
        with self.lock:
            try:
                return super().load()
            except FileNotFoundError:
                return []

    def get_by_id(self, notification_id: int) -> dict | None:
        for notification in self.get_all():
            if notification["id"] == notification_id:
                return notification
        return None

    def get_for_recipient(self, recipient_id: int) -> list[dict]:
        return [notification for notification in self.get_all() if notification["recipient_id"] == recipient_id]

    def create_many(self, records: list[dict]) -> list[dict]:
        """Add every notification of one event with a single save, and return them with their ids."""
        if not records:
            return []
        with self.lock:
            notifications = self.get_all()
            created = []
            for record in records:
                notification = {"id": self.next_id(notifications), **record}
                notifications.append(notification)
                created.append(notification)
            self.save(notifications)
            return created

    def mark_read(self, notification_id: int) -> dict | None:
        with self.lock:
            notifications = self.get_all()
            for notification in notifications:
                if notification["id"] == notification_id:
                    if not notification["is_read"]:
                        notification["is_read"] = True
                        self.save(notifications)
                    return notification
            return None

    def mark_all_read(self, recipient_id: int) -> int:
        """Mark every unread notification of the recipient read, and return how many changed."""
        with self.lock:
            notifications = self.get_all()
            changed = 0
            for notification in notifications:
                if notification["recipient_id"] == recipient_id and not notification["is_read"]:
                    notification["is_read"] = True
                    changed += 1
            if changed:
                self.save(notifications)
            return changed
