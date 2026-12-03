from fastapi import APIRouter, Depends

from app.api.dependencies import REPORTING_ONLY, get_report_service, require_reporting
from app.schemas.report import RestaurantRevenue, StatusCount, TopItem
from app.services.report_service import ReportService

# Every report needs the reporting role (managers, see REPORTING_ROLES). The check runs before
# any report is calculated, so a refused request reads no order data.
router = APIRouter(
    prefix="/reports",
    tags=["reports"],
    dependencies=[Depends(require_reporting)],
    responses=REPORTING_ONLY,
)


@router.get(
    "/revenue-by-restaurant",
    response_model=list[RestaurantRevenue],
    summary="Revenue by restaurant",
    description=(
        "Revenue per restaurant from **delivered** orders only, using the totals saved at checkout. "
        "Cancelled and in-progress orders never count. Amounts are exact to 2 decimals and sent as strings. "
        "Sorted by revenue (largest first), then restaurant id. Restaurants without a delivered order are "
        "left out, so an empty list means no order has been delivered yet."
    ),
)
def revenue_by_restaurant(service: ReportService = Depends(get_report_service)):
    return service.revenue_by_restaurant()


@router.get(
    "/top-items",
    response_model=list[TopItem],
    summary="Most-ordered items",
    description=(
        "Total quantity ordered per menu item over every order except cancelled ones (orders still in progress "
        "count). Names come from the order snapshots, so renamed or removed items still appear. Sorted by "
        "quantity (largest first), then menu item id. Empty when there are no orders."
    ),
)
def top_items(service: ReportService = Depends(get_report_service)):
    return service.top_items()


@router.get(
    "/orders-by-status",
    response_model=list[StatusCount],
    summary="Order counts by status",
    description=(
        "How many orders are in each status. Every status is listed, including those with 0 orders. "
        "Sorted by count (largest first), then status name."
    ),
)
def orders_by_status(service: ReportService = Depends(get_report_service)):
    return service.orders_by_status()
