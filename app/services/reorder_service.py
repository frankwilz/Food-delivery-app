from app.core.errors import ConflictError, NotFoundError
from app.repositories.restaurant_repository import RestaurantRepository
from app.services.cart_service import CartService
from app.services.checkout_service import RestaurantClosedError
from app.services.menu_service import MenuItemNotOrderableError, MenuService
from app.services.order_service import OrderService


class NothingToReorderError(ConflictError):
    def __init__(self, order_id: int):
        super().__init__(f"None of the items in order {order_id} can be ordered right now, so nothing was added")


class ReorderService:
    """"Order again": put a past order's items back in the cart.

    The past order is only read, never changed. The cart gets today's menu items, so it is priced
    from the **current** menu like any cart, and checkout checks everything again as usual.
    Items that can no longer be ordered are left out and reported, instead of refusing the whole reorder.
    """

    def __init__(
        self,
        order_service: OrderService,
        cart_service: CartService,
        menu_service: MenuService,
        restaurant_repository: RestaurantRepository,
    ):
        self.order_service = order_service
        self.cart_service = cart_service
        self.menu_service = menu_service
        self.restaurant_repository = restaurant_repository

    def reorder(self, customer_id: int, order_id: int) -> dict:
        # Only the caller's own orders: another customer's order is "not found", the same as for reads
        order = self.order_service.get_for_customer(customer_id, order_id)

        restaurant = self.restaurant_repository.get_by_id(order["restaurant_id"])
        if restaurant is None:
            raise NotFoundError(f"Restaurant {order['restaurant_id']} not found")
        # The same rule as checkout: a closed restaurant cannot take orders
        if not restaurant.get("is_open", True):
            raise RestaurantClosedError(restaurant)

        added, skipped, lines = [], [], []
        for line in order["items"]:
            summary = {"menu_item_id": line["menu_item_id"], "name": line["name"], "quantity": line["quantity"]}
            try:
                # The single "can this be ordered?" rule, shared with the cart and checkout
                item = self.menu_service.get_orderable_item(line["menu_item_id"])
            except (MenuItemNotOrderableError, NotFoundError) as error:
                skipped.append({**summary, "reason": str(error)})
                continue
            added.append(summary)
            lines.append((item, line["quantity"]))

        if not lines:
            raise NothingToReorderError(order_id)
        # All or nothing: a different-restaurant cart (409) or a quantity above the limit (400) changes nothing
        cart = self.cart_service.add_lines(customer_id, lines)
        return {"cart": cart, "added": added, "skipped": skipped}
