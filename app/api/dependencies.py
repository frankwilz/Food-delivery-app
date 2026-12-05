"""How every route gets its services, and who is signed in.

Each repository is built from its data file path in one function below, and each service is built
from repositories and other services through FastAPI dependencies. Routes ask for a service with
`Depends(get_..._service)` and never open a data file or build a service themselves.

File paths are read from `app.core.config` when a request arrives, not when this module is imported,
so tests (and `DATA_DIR`) only need to change them in one place.
"""

from collections.abc import Callable

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core import config
from app.repositories.cart_repository import CartRepository
from app.repositories.customer_repository import CustomerRepository
from app.repositories.delivery_repository import DeliveryRepository
from app.repositories.menu_item_repository import MenuItemRepository
from app.repositories.notification_repository import NotificationRepository
from app.repositories.order_repository import OrderRepository
from app.repositories.restaurant_repository import RestaurantRepository
from app.repositories.review_repository import ReviewRepository
from app.schemas.customer import MANAGER, ROLES
from app.schemas.error import ErrorResponse
from app.services.auth_service import (
    AuthService,
    NotAuthenticatedError,
    RoleRequiredError,
)
from app.services.cart_service import CartService
from app.services.checkout_service import CheckoutService
from app.services.customer_service import CustomerService
from app.services.delivery_service import DeliveryService
from app.services.favourite_service import FavouriteService
from app.services.menu_service import MenuService
from app.services.notification_service import NotificationService
from app.services.notifier import Notifier
from app.services.order_service import OrderService
from app.services.reorder_service import ReorderService
from app.services.report_service import ReportService
from app.services.restaurant_service import RestaurantService
from app.services.review_service import ReviewService

# --- Repositories: the only place a data file path is turned into a repository ---


def get_customer_repository() -> CustomerRepository:
    return CustomerRepository(config.CUSTOMERS_FILE)


def get_restaurant_repository() -> RestaurantRepository:
    return RestaurantRepository(config.RESTAURANTS_FILE)


def get_menu_item_repository() -> MenuItemRepository:
    return MenuItemRepository(config.MENU_ITEMS_FILE)


def get_cart_repository() -> CartRepository:
    return CartRepository(config.CARTS_FILE)


def get_order_repository() -> OrderRepository:
    return OrderRepository(config.ORDERS_FILE)


def get_delivery_repository() -> DeliveryRepository:
    return DeliveryRepository(config.DELIVERIES_FILE)


def get_notification_repository() -> NotificationRepository:
    return NotificationRepository(config.NOTIFICATIONS_FILE)


# --- Services: built from the repositories and services they need ---


def get_notifier(
    notifications: NotificationRepository = Depends(get_notification_repository),
    customers: CustomerRepository = Depends(get_customer_repository),
) -> Notifier:
    return Notifier(notifications, customers)


def get_notification_service(
    notifications: NotificationRepository = Depends(get_notification_repository),
) -> NotificationService:
    return NotificationService(notifications)


def get_customer_service(repository: CustomerRepository = Depends(get_customer_repository)) -> CustomerService:
    return CustomerService(repository)


def get_favourite_service(
    customers: CustomerRepository = Depends(get_customer_repository),
    restaurants: RestaurantRepository = Depends(get_restaurant_repository),
) -> FavouriteService:
    return FavouriteService(customers, restaurants)


def get_restaurant_service(repository: RestaurantRepository = Depends(get_restaurant_repository)) -> RestaurantService:
    return RestaurantService(repository)


def get_menu_service(
    menu_items: MenuItemRepository = Depends(get_menu_item_repository),
    restaurants: RestaurantRepository = Depends(get_restaurant_repository),
) -> MenuService:
    return MenuService(menu_items, restaurants)


def get_cart_service(
    carts: CartRepository = Depends(get_cart_repository),
    menu_service: MenuService = Depends(get_menu_service),
    customer_service: CustomerService = Depends(get_customer_service),
) -> CartService:
    return CartService(carts, menu_service, customer_service)


def get_checkout_service(
    customer_service: CustomerService = Depends(get_customer_service),
    carts: CartRepository = Depends(get_cart_repository),
    restaurants: RestaurantRepository = Depends(get_restaurant_repository),
    cart_service: CartService = Depends(get_cart_service),
    menu_service: MenuService = Depends(get_menu_service),
    orders: OrderRepository = Depends(get_order_repository),
    notifier: Notifier = Depends(get_notifier),
) -> CheckoutService:
    return CheckoutService(customer_service, carts, restaurants, cart_service, menu_service, orders, notifier)


def get_order_service(
    orders: OrderRepository = Depends(get_order_repository),
    notifier: Notifier = Depends(get_notifier),
) -> OrderService:
    return OrderService(orders, notifier)


def get_reorder_service(
    order_service: OrderService = Depends(get_order_service),
    cart_service: CartService = Depends(get_cart_service),
    menu_service: MenuService = Depends(get_menu_service),
    restaurants: RestaurantRepository = Depends(get_restaurant_repository),
) -> ReorderService:
    return ReorderService(order_service, cart_service, menu_service, restaurants)


def get_delivery_service(
    deliveries: DeliveryRepository = Depends(get_delivery_repository),
    orders: OrderRepository = Depends(get_order_repository),
    customers: CustomerRepository = Depends(get_customer_repository),
    notifier: Notifier = Depends(get_notifier),
) -> DeliveryService:
    return DeliveryService(deliveries, orders, customers, notifier)


def get_report_service(
    orders: OrderRepository = Depends(get_order_repository),
    restaurants: RestaurantRepository = Depends(get_restaurant_repository),
) -> ReportService:
    return ReportService(orders, restaurants)


def get_review_service(
    orders: OrderRepository = Depends(get_order_repository),
    menu: MenuService = Depends(get_menu_service),
) -> ReviewService:
    return ReviewService(ReviewRepository(config.REVIEWS_FILE), orders, menu)


# Declares the "Bearer token" scheme in /docs, which adds the Authorize button.
# auto_error=False lets a missing header reach get_current_customer, so every 401
# has the same JSON shape as the other errors.
bearer_scheme = HTTPBearer(
    auto_error=False,
    description="Paste the `access_token` returned by `POST /auth/login`.",
)


def get_auth_service(repository: CustomerRepository = Depends(get_customer_repository)) -> AuthService:
    return AuthService(repository)


# --- Who is signed in ---


def get_current_customer(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    service: AuthService = Depends(get_auth_service),
) -> dict:
    """Return the active customer identified by `Authorization: Bearer <token>`.

    Raises a 401 if the header or token is missing, invalid or expired, and a 403 if the
    account has been deactivated.

    Add `customer: dict = Depends(get_current_customer)` to any route that needs a signed-in customer.
    """
    if credentials is None:
        raise NotAuthenticatedError()
    return service.get_customer_for_token(credentials.credentials)


def require_roles(*roles: str) -> Callable[..., dict]:
    """Build a dependency that only lets through a signed-in, active account with one of these roles.

    401 without a valid token, 403 if the account is deactivated or has another role. Use it as
    `dependencies=[Depends(require_manager)]` on a route, or as a parameter to get the account,
    e.g. `account: dict = Depends(require_roles(MANAGER, DRIVER))`.

    The roles are checked when the dependency is built (at import), so a misspelt role fails at
    startup instead of silently refusing everyone.
    """
    if not roles:
        raise ValueError("require_roles needs at least one role")
    unknown = [role for role in roles if role not in ROLES]
    if unknown:
        raise ValueError(f"Unknown role(s) {unknown}; the roles are {list(ROLES)}")

    def check_role(customer: dict = Depends(get_current_customer)) -> dict:
        if customer["role"] not in roles:
            raise RoleRequiredError(*roles)
        return customer

    return check_role


# Created once, so every manager-only route shares the same dependency
require_manager = require_roles(MANAGER)

# Who may read the reports. Decided in #123: managers only, without a separate reporting role.
# Adding a role here is all it takes to open the reports to it.
REPORTING_ROLES = (MANAGER,)
require_reporting = require_roles(*REPORTING_ROLES)

# The extra error responses of a manager-only route, for its `responses=` in /docs
MANAGER_ONLY = {
    401: {"model": ErrorResponse, "description": "The token is missing, invalid or expired"},
    403: {"model": ErrorResponse, "description": "The account is not a manager, or has been deactivated"},
}

# The extra error responses of a reporting route, for its `responses=` in /docs
REPORTING_ONLY = {
    401: {"model": ErrorResponse, "description": "The token is missing, invalid or expired"},
    403: {
        "model": ErrorResponse,
        "description": "The account does not have the reporting role (manager), or has been deactivated",
    },
}
