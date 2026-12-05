from app.core.errors import RestaurantNotFoundError
from app.repositories.customer_repository import CustomerRepository
from app.repositories.json_repository import transaction
from app.repositories.restaurant_repository import RestaurantRepository

# Saved on the account's own record in customers.json. Accounts saved before favourites existed simply
# have no such field, which means no favourites, so no data file needs to change.
FAVOURITES_FIELD = "favourite_restaurant_ids"


class FavouriteService:
    """The signed-in account's favourite restaurants.

    Only restaurant ids are stored, newest first, so a favourite always shows the restaurant as it is
    now (renamed, closed or reopened). A closed restaurant can still be saved.
    """

    def __init__(self, customer_repository: CustomerRepository, restaurant_repository: RestaurantRepository):
        self.customer_repository = customer_repository
        self.restaurant_repository = restaurant_repository

    def list_for(self, customer_id: int) -> list[dict]:
        """The saved restaurants, most recently saved first."""
        restaurants = []
        for restaurant_id in self._ids(customer_id):
            restaurant = self.restaurant_repository.get_by_id(restaurant_id)
            # Restaurants are never deleted, so this only skips ids edited in by hand
            if restaurant is not None:
                restaurants.append(restaurant)
        return restaurants

    def add(self, customer_id: int, restaurant_id: int) -> list[dict]:
        """Save a restaurant (404 if it does not exist). Saving it again changes nothing."""
        if self.restaurant_repository.get_by_id(restaurant_id) is None:
            raise RestaurantNotFoundError(restaurant_id)
        # Locked, so two saves at once cannot overwrite each other's change
        with transaction(self.customer_repository):
            ids = self._ids(customer_id)
            if restaurant_id not in ids:
                self.customer_repository.update(customer_id, {FAVOURITES_FIELD: [restaurant_id, *ids]})
        return self.list_for(customer_id)

    def remove(self, customer_id: int, restaurant_id: int) -> list[dict]:
        """Unsave a restaurant. Removing one that is not saved changes nothing."""
        with transaction(self.customer_repository):
            ids = self._ids(customer_id)
            if restaurant_id in ids:
                self.customer_repository.update(
                    customer_id, {FAVOURITES_FIELD: [saved for saved in ids if saved != restaurant_id]}
                )
        return self.list_for(customer_id)

    def _ids(self, customer_id: int) -> list[int]:
        customer = self.customer_repository.get_by_id(customer_id) or {}
        return list(customer.get(FAVOURITES_FIELD, []))
