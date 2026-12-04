import { ROLES, hasRole } from "./roles.mjs";

// Delivery statuses and which buttons to offer (7.5). Like orders.mjs, this only decides what the page
// shows: the API checks every move again (DELIVERY_TRANSITIONS and the role checks in
// app/services/delivery_service.py).
export const DELIVERY_STATUSES = Object.freeze(["pending", "assigned", "picked_up", "delivered", "cancelled"]);

export const DELIVERY_STATUS_LABELS = Object.freeze({
  pending: "Waiting for a driver",
  assigned: "Driver assigned",
  picked_up: "Picked up",
  delivered: "Delivered",
  cancelled: "Cancelled",
});

export const deliveryStatusLabel = (status) => DELIVERY_STATUS_LABELS[status] ?? status;

const ACTIVE = Object.freeze(["pending", "assigned", "picked_up"]);
export const isActiveDelivery = (delivery) => ACTIVE.includes(delivery?.status);

export const isDriver = (user) => hasRole(user, ROLES.DRIVER);

// The steps the assigned driver (or a manager) makes with PATCH /deliveries/{id}/status
const DRIVER_NEXT = Object.freeze({ assigned: "picked_up", picked_up: "delivered" });
export const nextDriverStatus = (delivery) => DRIVER_NEXT[delivery?.status] ?? null;
export const driverActionLabel = (status) => (status === "picked_up" ? "Mark picked up" : "Mark delivered");

// A manager can create a delivery for a ready order that has no active one
export const canCreateDelivery = (order, delivery) => order?.status === "ready" && !isActiveDelivery(delivery);
// ...set or change the driver until the food is picked up, and cancel until then
export const canAssignDriver = (delivery) => delivery?.status === "pending" || delivery?.status === "assigned";
export const canCancelDelivery = (delivery, role) => role === ROLES.MANAGER && canAssignDriver(delivery);

// For the manager's order queue: each order's current delivery (its active one, or else the newest),
// from the list GET /deliveries returns
export function deliveriesByOrder(deliveries) {
  const byOrder = new Map();
  for (const delivery of [...deliveries].sort((a, b) => a.id - b.id)) {
    const current = byOrder.get(delivery.order_id);
    if (!current || !isActiveDelivery(current) || isActiveDelivery(delivery)) byOrder.set(delivery.order_id, delivery);
  }
  return byOrder;
}

// What the customer sees on their order: the steps so far, and which one the delivery is on
export function deliveryProgress(delivery) {
  if (delivery?.status === "cancelled") return [{ status: "cancelled", label: deliveryStatusLabel("cancelled"), state: "current" }];
  const steps = ["pending", "assigned", "picked_up", "delivered"];
  const at = steps.indexOf(delivery?.status);
  return steps.map((status, index) => ({
    status,
    label: deliveryStatusLabel(status),
    state: index < at || (index === at && status === "delivered") ? "done" : index === at ? "current" : "todo",
  }));
}

// The delivery calls, as request paths and options for the shared API client
const json = (method, body) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const id = (value) => encodeURIComponent(value);
export const deliveryCalls = Object.freeze({
  create: (orderId, driverId) => ["/orders/" + id(orderId) + "/delivery",
    driverId == null ? { method: "POST" } : json("POST", { driver_id: Number(driverId) })],
  forOrder: (orderId) => ["/orders/" + id(orderId) + "/delivery", undefined],
  listAll: (status) => ["/deliveries" + (status ? "?status=" + encodeURIComponent(status) : ""), undefined],
  mine: () => ["/deliveries/mine", undefined],
  get: (deliveryId) => ["/deliveries/" + id(deliveryId), undefined],
  assignDriver: (deliveryId, driverId) => ["/deliveries/" + id(deliveryId) + "/driver", json("PATCH", { driver_id: Number(driverId) })],
  changeStatus: (deliveryId, status) => ["/deliveries/" + id(deliveryId) + "/status", json("PATCH", { status })],
  drivers: () => ["/drivers", undefined],
});
