import { ROLES, isManager } from "./roles.mjs";

// Order statuses and which buttons to offer. This only decides what the page shows: the API checks
// every move again (ORDER_TRANSITIONS and the role checks in app/services/order_service.py).
export const ORDER_STATUSES = Object.freeze(["placed", "preparing", "ready", "out_for_delivery", "delivered", "cancelled"]);

export const ORDER_STATUS_LABELS = Object.freeze({
  placed: "Placed",
  preparing: "Preparing",
  ready: "Ready",
  out_for_delivery: "Out for delivery",
  delivered: "Delivered",
  cancelled: "Cancelled",
});

export const statusLabel = (status) => ORDER_STATUS_LABELS[status] ?? status;

// The kitchen steps a manager makes with PATCH /orders/{id}/status
const MANAGER_NEXT = Object.freeze({ placed: "preparing", preparing: "ready" });
export const nextManagerStatus = (order) => MANAGER_NEXT[order?.status] ?? null;

// POST /orders/{id}/cancel: a customer while placed, a manager while placed or preparing
export function canCancel(order, role) {
  if (role === ROLES.MANAGER) return order?.status === "placed" || order?.status === "preparing";
  if (role === ROLES.CUSTOMER) return order?.status === "placed";
  return false;
}

export const canManageOrders = isManager;

// The three order-management calls, as request paths and options for the shared API client
const json = (method, body) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
export const orderCalls = Object.freeze({
  listAll: (status) => ["/orders/all" + (status ? "?status=" + encodeURIComponent(status) : ""), undefined],
  changeStatus: (id, status) => ["/orders/" + encodeURIComponent(id) + "/status", json("PATCH", { status })],
  cancel: (id) => ["/orders/" + encodeURIComponent(id) + "/cancel", { method: "POST" }],
});
