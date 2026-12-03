from app.repositories.json_repository import JsonRepository


class DeliveryRepository(JsonRepository):
    """The only code allowed to read or write data/deliveries.json.

    Saves are atomic (inherited from JsonRepository.save). Deliveries are never deleted, so
    next_id (max + 1) never hands out an id that was used before.
    """

    def get_by_id(self, delivery_id: int) -> dict | None:
        for delivery in self.get_all():
            if delivery["id"] == delivery_id:
                return delivery
        return None

    def get_by_order_id(self, order_id: int) -> dict | None:
        for delivery in self.get_all():
            if delivery["order_id"] == order_id:
                return delivery
        return None

    def create(self, delivery_data: dict) -> dict:
        with self.lock:
            deliveries = self.get_all()
            new_delivery = {**delivery_data, "id": self.next_id(deliveries)}
            deliveries.append(new_delivery)
            self.save(deliveries)
            return new_delivery

    def update(self, delivery_id: int, changes: dict) -> dict | None:
        with self.lock:
            deliveries = self.get_all()
            for delivery in deliveries:
                if delivery["id"] == delivery_id:
                    # The id and the order it belongs to are never overwritten
                    delivery.update({k: v for k, v in changes.items() if k not in ("id", "order_id")})
                    self.save(deliveries)
                    return delivery
            return None
