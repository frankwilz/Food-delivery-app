"""Review storage shares the app's atomic writes and per-file transaction locks."""

from app.repositories.json_repository import JsonRepository


class ReviewRepository(JsonRepository):
    def load(self) -> list[dict]:
        # Older installations/volumes have six files. Missing reviews mean an empty collection;
        # the first successful review creates it, without a reset or writes during public reads.
        with self.lock:
            try:
                return super().load()
            except FileNotFoundError:
                return []

    def create(self, data: dict) -> dict:
        with self.lock:
            records = self.get_all()
            record = {**data, "id": self.next_id(records)}
            records.append(record)
            self.save(records)
            return record

