import test from 'node:test';
import assert from 'node:assert/strict';
import {
  DELIVERY_STATUSES, canAssignDriver, canCancelDelivery, canCreateDelivery, deliveriesByOrder, deliveryCalls,
  deliveryProgress, deliveryStatusLabel, driverActionLabel, isActiveDelivery, isDriver, nextDriverStatus,
} from '../../frontend/deliveries.mjs';

test('every delivery status has a label, in lifecycle order', () => {
  assert.deepEqual(DELIVERY_STATUSES.map(deliveryStatusLabel),
    ['Waiting for a driver', 'Driver assigned', 'Picked up', 'Delivered', 'Cancelled']);
  assert.equal(deliveryStatusLabel('unknown'), 'unknown');
});

test('pending, assigned and picked up are active; delivered and cancelled are not', () => {
  assert.deepEqual(DELIVERY_STATUSES.filter(status => isActiveDelivery({ status })), ['pending', 'assigned', 'picked_up']);
  assert.equal(isActiveDelivery(undefined), false);
});

test('a driver is offered only the next step the API allows', () => {
  const next = Object.fromEntries(DELIVERY_STATUSES.map(status => [status, nextDriverStatus({ status })]));
  assert.deepEqual(next, { pending: null, assigned: 'picked_up', picked_up: 'delivered', delivered: null, cancelled: null });
  assert.equal(driverActionLabel('picked_up'), 'Mark picked up');
  assert.equal(driverActionLabel('delivered'), 'Mark delivered');
});

test('only drivers get the driver page', () => {
  assert.equal(isDriver({ role: 'driver' }), true);
  for (const user of [null, { role: 'customer' }, { role: 'manager' }]) assert.equal(isDriver(user), false);
});

test('a manager can create a delivery only for a ready order without an active one', () => {
  assert.equal(canCreateDelivery({ status: 'ready' }, undefined), true);
  assert.equal(canCreateDelivery({ status: 'ready' }, { status: 'cancelled' }), true);
  for (const status of ['pending', 'assigned', 'picked_up']) assert.equal(canCreateDelivery({ status: 'ready' }, { status }), false);
  for (const status of ['placed', 'preparing', 'out_for_delivery', 'delivered', 'cancelled']) {
    assert.equal(canCreateDelivery({ status }, undefined), false, status);
  }
});

test('the driver can be set and the delivery cancelled only before pickup, and cancelling is for managers', () => {
  assert.deepEqual(DELIVERY_STATUSES.filter(status => canAssignDriver({ status })), ['pending', 'assigned']);
  assert.deepEqual(DELIVERY_STATUSES.filter(status => canCancelDelivery({ status }, 'manager')), ['pending', 'assigned']);
  assert.deepEqual(DELIVERY_STATUSES.filter(status => canCancelDelivery({ status }, 'driver')), []);
});

test('each order shows its active delivery, or else its newest one', () => {
  const byOrder = deliveriesByOrder([
    { id: 3, order_id: 8, status: 'pending' },
    { id: 1, order_id: 8, status: 'cancelled' },
    { id: 2, order_id: 7, status: 'cancelled' },
    { id: 4, order_id: 7, status: 'cancelled' },
  ]);
  assert.equal(byOrder.get(8).id, 3);
  assert.equal(byOrder.get(7).id, 4);
  assert.equal(byOrder.get(1), undefined);
});

test('the customer sees which delivery step their order is on', () => {
  const states = status => deliveryProgress({ status }).map(step => step.state);
  assert.deepEqual(deliveryProgress({ status: 'assigned' }).map(step => step.label),
    ['Waiting for a driver', 'Driver assigned', 'Picked up', 'Delivered']);
  assert.deepEqual(states('pending'), ['current', 'todo', 'todo', 'todo']);
  assert.deepEqual(states('picked_up'), ['done', 'done', 'current', 'todo']);
  assert.deepEqual(states('delivered'), ['done', 'done', 'done', 'done']);
  assert.deepEqual(deliveryProgress({ status: 'cancelled' }), [{ status: 'cancelled', label: 'Cancelled', state: 'current' }]);
});

test('delivery calls use the 7.4 endpoints', () => {
  assert.deepEqual(deliveryCalls.create(8), ['/orders/8/delivery', { method: 'POST' }]);
  const [createPath, createOptions] = deliveryCalls.create(8, '5');
  assert.equal(createPath, '/orders/8/delivery');
  assert.equal(createOptions.method, 'POST');
  assert.equal(createOptions.headers['Content-Type'], 'application/json');
  assert.deepEqual(JSON.parse(createOptions.body), { driver_id: 5 });

  assert.deepEqual(deliveryCalls.forOrder(8), ['/orders/8/delivery', undefined]);
  assert.deepEqual(deliveryCalls.listAll(), ['/deliveries', undefined]);
  assert.deepEqual(deliveryCalls.listAll('pending'), ['/deliveries?status=pending', undefined]);
  assert.deepEqual(deliveryCalls.mine(), ['/deliveries/mine', undefined]);
  assert.deepEqual(deliveryCalls.get(5), ['/deliveries/5', undefined]);
  assert.deepEqual(deliveryCalls.drivers(), ['/drivers', undefined]);

  const [assignPath, assignOptions] = deliveryCalls.assignDriver(5, '5');
  assert.equal(assignPath, '/deliveries/5/driver');
  assert.equal(assignOptions.method, 'PATCH');
  assert.deepEqual(JSON.parse(assignOptions.body), { driver_id: 5 });

  const [statusPath, statusOptions] = deliveryCalls.changeStatus(5, 'picked_up');
  assert.equal(statusPath, '/deliveries/5/status');
  assert.equal(statusOptions.method, 'PATCH');
  assert.deepEqual(JSON.parse(statusOptions.body), { status: 'picked_up' });
});

test('ids are escaped in delivery paths', () => {
  assert.equal(deliveryCalls.get('5/../x')[0], '/deliveries/5%2F..%2Fx');
});
