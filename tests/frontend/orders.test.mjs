import test from 'node:test';
import assert from 'node:assert/strict';
import { ORDER_STATUSES, canCancel, canManageOrders, nextManagerStatus, orderCalls, statusLabel } from '../../frontend/orders.mjs';

test('every order status has a label, in lifecycle order', () => {
  assert.deepEqual(ORDER_STATUSES.map(statusLabel),
    ['Placed', 'Preparing', 'Ready', 'Out for delivery', 'Delivered', 'Cancelled']);
  assert.equal(statusLabel('unknown'), 'unknown');
});

test('a manager is offered only the next kitchen step', () => {
  const next = Object.fromEntries(ORDER_STATUSES.map(status => [status, nextManagerStatus({ status })]));
  assert.deepEqual(next, { placed: 'preparing', preparing: 'ready', ready: null,
    out_for_delivery: null, delivered: null, cancelled: null });
});

test('cancel is offered to the roles and statuses the API accepts', () => {
  const cancellable = role => ORDER_STATUSES.filter(status => canCancel({ status }, role));
  assert.deepEqual(cancellable('customer'), ['placed']);
  assert.deepEqual(cancellable('manager'), ['placed', 'preparing']);
  assert.deepEqual(cancellable('driver'), []);
  assert.deepEqual(cancellable(undefined), []);
});

test('only managers can open the order queue', () => {
  assert.equal(canManageOrders({ role: 'manager' }), true);
  for (const user of [null, { role: 'customer' }, { role: 'driver' }]) assert.equal(canManageOrders(user), false);
});

test('order calls use the 6.2-6.4 endpoints', () => {
  assert.deepEqual(orderCalls.listAll(), ['/orders/all', undefined]);
  assert.deepEqual(orderCalls.listAll('out_for_delivery'), ['/orders/all?status=out_for_delivery', undefined]);
  const [path, options] = orderCalls.changeStatus(7, 'ready');
  assert.equal(path, '/orders/7/status');
  assert.equal(options.method, 'PATCH');
  assert.equal(options.headers['Content-Type'], 'application/json');
  assert.deepEqual(JSON.parse(options.body), { status: 'ready' });
  assert.deepEqual(orderCalls.cancel(7), ['/orders/7/cancel', { method: 'POST' }]);
});
