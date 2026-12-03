import test from 'node:test';
import assert from 'node:assert/strict';
import { createShopping } from '../../frontend/shopping.mjs';

// Small DOM adapter: exercise user actions and API responses without a browser dependency.
class Element {
  constructor(tag, props = {}, children = []) {
    this.tag = tag; this.children = children.flat(); this.events = {};
    Object.assign(this, props);
  }
  append(...children) { this.children.push(...children.flat()); }
  addEventListener(name, fn) { this.events[name] = fn; }
  setAttribute(name, value) { this[name] = value; }
  set textContent(value) { this.children = [value]; }
  get textContent() { return this.children.map(child => child instanceof Element ? child.textContent : child).join(' '); }
  querySelectorAll(selector) {
    return this.children.filter(child => child instanceof Element).flatMap(child =>
      [...(selector.split(', ').includes(child.tag) ? [child] : []), ...child.querySelectorAll(selector)]);
  }
  reportValidity() {
    return this.querySelectorAll('input').every(input =>
      Number.isInteger(Number(input.value)) && Number(input.value) >= input.min && Number(input.value) <= input.max);
  }
  async fire(name) { if (!this.disabled) await this.events[name]?.({ preventDefault() {} }); }
}
const el = (tag, props, ...children) => new Element(tag, props, children);
const flush = () => new Promise(resolve => setImmediate(resolve));
const user = { id: 1, delivery_address: '10 Original Street' };
const cart = {
  id: 3, items: [{ menu_item_id: 1, name: 'Pizza', quantity: 2, unit_price: 10, line_total: 20, is_orderable: true }],
  subtotal: 77.77, total: 77.77,
};
function setup(handler) {
  globalThis.location = { hash: '#/cart' };
  const app = el('main', {});
  const calls = [], destinations = [];
  let currentUser = user;
  const shopping = createShopping({ app, el, money: value => '$' + value.toFixed(2),
    getUser: () => currentUser,
    request: async (path, options) => { calls.push({ path, options }); return handler(path, options); },
    navigate: path => { destinations.push(path); location.hash = path; }, toast() {},
  });
  const findButton = name => app.querySelectorAll('button').find(node => node.textContent === name);
  return { app, shopping, calls, destinations, findButton, setUser(value) { currentUser = value; } };
}

test('cart totals come from the API, and a quantity update renders the new server total', async () => {
  const screen = setup((path, options) => options?.method === 'PATCH' ? { ...cart, total: 90, subtotal: 90 } : cart);
  await screen.shopping.showCart();
  assert.match(screen.app.textContent, /\$77\.77/); // Deliberately differs from unit price × quantity.
  const form = screen.app.querySelectorAll('form')[0];
  form.querySelectorAll('input')[0].value = '3';
  await form.fire('submit'); await flush();
  assert.equal(screen.calls[1].path, '/cart/items/1');
  assert.deepEqual(JSON.parse(screen.calls[1].options.body), { quantity: 3 });
  assert.match(screen.app.textContent, /\$90\.00/);
});

test('invalid quantity is refused before a cart update request', async () => {
  const screen = setup(() => cart);
  await screen.shopping.showCart();
  const form = screen.app.querySelectorAll('form')[0];
  form.querySelectorAll('input')[0].value = '0';
  await form.fire('submit'); await flush();
  assert.equal(screen.calls.length, 1);
});

test('remove and clear render the cart returned by the server', async () => {
  for (const [label, path] of [['Remove Pizza', '/cart/items/1'], ['Clear cart', '/cart']]) {
    const screen = setup((_, options) => options?.method === 'DELETE' ? { items: [] } : cart);
    await screen.shopping.showCart();
    await screen.findButton(label).fire('click'); await flush();
    assert.deepEqual(screen.calls[1], { path, options: { method: 'DELETE' } });
    assert.match(screen.app.textContent, /Your cart is empty/);
  }
});

test('checkout failure keeps the cart visible and allows retry; success opens the saved order', async () => {
  let fail = true;
  const screen = setup((path) => {
    if (path !== '/checkout') return cart;
    if (fail) throw new Error('409 Pizza is unavailable');
    return { id: 42 };
  });
  await screen.shopping.showCart();
  await screen.findButton('Place order').fire('click');
  assert.match(screen.app.textContent, /409 Pizza is unavailable/);
  assert.match(screen.app.textContent, /\$77\.77/);
  assert.equal(screen.findButton('Place order').disabled, false);
  fail = false;
  await screen.findButton('Place order').fire('click');
  assert.deepEqual(screen.destinations, ['#/orders/42']);
});

test('a late cart response cannot render after signing out or switching accounts', async () => {
  let resolve;
  const screen = setup(() => new Promise(done => { resolve = done; }));
  const pending = screen.shopping.showCart();
  screen.setUser({ id: 2 });
  screen.app.textContent = 'Another account';
  resolve(cart); await pending;
  assert.equal(screen.app.textContent, 'Another account');
});

test('order confirmation displays stored snapshots and API totals without reading the menu', async () => {
  const order = { ...cart, id: 42, status: 'placed', created_at: '2026-11-18T12:00:00Z', delivery_address: '99 Saved Street' };
  const screen = setup(() => order);
  location.hash = '#/orders/42';
  await screen.shopping.showOrder(42);
  assert.deepEqual(screen.calls.map(call => call.path), ['/orders/42']);
  assert.match(screen.app.textContent, /99 Saved Street/);
  assert.match(screen.app.textContent, /Placed/);
  assert.match(screen.app.textContent, /\$77\.77/);
});

test('adding an item submits its quantity and preserves the backend mixed-restaurant error', async () => {
  const screen = setup(() => { throw new Error('409 Clear the cart to order from another restaurant.'); });
  const actions = screen.shopping.menuActions({ id: 4, name: 'Taco', is_active: true, is_available: true }, true);
  const form = actions.querySelectorAll('form')[0];
  form.querySelectorAll('input')[0].value = '2';
  await form.fire('submit');
  assert.deepEqual(JSON.parse(screen.calls[0].options.body), { menu_item_id: 4, quantity: 2 });
  assert.match(actions.textContent, /Clear the cart to order from another restaurant/);
});

test('signed-out users and unavailable items cannot submit an add-to-cart form', () => {
  const screen = setup(() => { throw new Error('No request expected'); });
  screen.setUser(null);
  const item = { id: 1, name: 'Pizza', is_active: true, is_available: true };
  const signedOut = screen.shopping.menuActions(item, true);
  assert.match(signedOut.textContent, /Sign in to order/);
  assert.equal(signedOut.querySelectorAll('form').length, 0);
  screen.setUser(user);
  const unavailable = screen.shopping.menuActions({ ...item, is_available: false }, true);
  assert.match(unavailable.textContent, /Currently unavailable/);
  assert.equal(unavailable.querySelectorAll('form').length, 0);
});

// ---------- 6.5: order status, cancel, manager order queue ----------
const placedOrder = { ...cart, id: 42, customer_id: 1, restaurant_id: 1, status: 'placed',
  created_at: '2026-11-18T12:00:00Z', delivery_address: '99 Saved Street' };
const customer = { ...user, role: 'customer' };
const manager = { id: 9, role: 'manager' };
const pillOf = node => node.querySelectorAll('span').find(span => span.class?.startsWith('status-pill'));

test('order detail shows a status pill and a Cancel button only while the customer may cancel', async () => {
  for (const [status, offered] of [['placed', true], ['preparing', false], ['ready', false], ['delivered', false], ['cancelled', false]]) {
    const screen = setup(() => ({ ...placedOrder, status }));
    screen.setUser(customer);
    location.hash = '#/orders/42';
    await screen.shopping.showOrder(42);
    assert.equal(pillOf(screen.app).class, 'status-pill status-' + status);
    assert.equal(Boolean(screen.findButton('Cancel order')), offered, status);
  }
});

test('cancelling posts to the cancel endpoint and renders the order the API returns', async () => {
  const screen = setup((path, options) => options?.method === 'POST' ? { ...placedOrder, status: 'cancelled' } : placedOrder);
  screen.setUser(customer);
  location.hash = '#/orders/42';
  await screen.shopping.showOrder(42);
  await screen.findButton('Cancel order').fire('click'); await flush();
  assert.deepEqual(screen.calls[1], { path: '/orders/42/cancel', options: { method: 'POST' } });
  assert.equal(pillOf(screen.app).textContent, 'Cancelled');
  assert.equal(screen.findButton('Cancel order'), undefined);
});

test('a refused cancel shows the API message and the order as it is now', async () => {
  const screen = setup((path, options) => {
    if (options?.method === 'POST') throw new Error("Order 42 is 'preparing'; a customer can only cancel an order that is still 'placed'.");
    return placedOrder;
  });
  screen.setUser(customer);
  location.hash = '#/orders/42';
  await screen.shopping.showOrder(42);
  await screen.findButton('Cancel order').fire('click'); await flush();
  assert.match(screen.app.textContent, /can only cancel an order that is still 'placed'/);
  assert.equal(pillOf(screen.app).textContent, 'Placed');
  assert.ok(!screen.findButton('Cancel order').disabled);
});

test('when the order moved on before the cancel, the page shows its new status without the button', async () => {
  let status = 'placed';
  const screen = setup((path, options) => {
    if (options?.method === 'POST') { status = 'preparing'; throw new Error("409 Order 42 is 'preparing'"); }
    return { ...placedOrder, status };
  });
  screen.setUser(customer);
  location.hash = '#/orders/42';
  await screen.shopping.showOrder(42);
  await screen.findButton('Cancel order').fire('click'); await flush();
  assert.deepEqual(screen.calls.map(call => call.path), ['/orders/42', '/orders/42/cancel', '/orders/42']);
  assert.equal(pillOf(screen.app).textContent, 'Preparing');
  assert.equal(screen.findButton('Cancel order'), undefined);
  assert.match(screen.app.textContent, /409 Order 42 is 'preparing'/);
});

test('order history shows each order as a status pill', async () => {
  const screen = setup(() => [placedOrder, { ...placedOrder, id: 41, status: 'out_for_delivery' }]);
  location.hash = '#/orders';
  await screen.shopping.showOrders();
  assert.deepEqual(screen.app.querySelectorAll('span').filter(span => span.class?.startsWith('status-pill'))
    .map(span => span.textContent), ['Placed', 'Out for delivery']);
});

test('the order queue is only for managers and makes no request otherwise', async () => {
  for (const account of [null, customer, { id: 5, role: 'driver' }]) {
    const screen = setup(() => { throw new Error('No request expected'); });
    screen.setUser(account);
    location.hash = '#/order-queue';
    await screen.shopping.showOrderQueue();
    assert.match(screen.app.textContent, /only available to managers/);
    assert.equal(screen.calls.length, 0);
  }
});

test('the order queue offers only the moves the API allows for each status', async () => {
  const orders = ['placed', 'preparing', 'ready', 'out_for_delivery', 'delivered', 'cancelled']
    .map((status, index) => ({ ...placedOrder, id: index + 1, status }));
  const screen = setup(() => orders);
  screen.setUser(manager);
  location.hash = '#/order-queue';
  await screen.shopping.showOrderQueue();
  assert.equal(screen.calls[0].path, '/orders/all');
  const buttonsFor = id => screen.app.querySelectorAll('article').find(card => card.textContent.includes('Order #' + id + ' '))
    .querySelectorAll('button').map(node => node.textContent);
  assert.deepEqual(buttonsFor(1), ['Mark preparing', 'Cancel order']);
  assert.deepEqual(buttonsFor(2), ['Mark ready', 'Cancel order']);
  for (const id of [3, 4, 5, 6]) assert.deepEqual(buttonsFor(id), []);
});

test('a manager action sends the right request, then reloads the queue', async () => {
  let status = 'placed';
  const screen = setup((path, options) => {
    if (options?.method === 'PATCH') { status = JSON.parse(options.body).status; return { ...placedOrder, status }; }
    if (options?.method === 'POST') { status = 'cancelled'; return { ...placedOrder, status }; }
    return [{ ...placedOrder, status }];
  });
  screen.setUser(manager);
  location.hash = '#/order-queue';
  await screen.shopping.showOrderQueue();
  await screen.findButton('Mark preparing').fire('click'); await flush();
  assert.equal(screen.calls[1].path, '/orders/42/status');
  assert.equal(screen.calls[1].options.method, 'PATCH');
  assert.deepEqual(JSON.parse(screen.calls[1].options.body), { status: 'preparing' });
  assert.equal(screen.calls[2].path, '/orders/all');
  assert.equal(pillOf(screen.app).textContent, 'Preparing');
  await screen.findButton('Cancel order').fire('click'); await flush();
  assert.deepEqual(screen.calls[3], { path: '/orders/42/cancel', options: { method: 'POST' } });
  assert.equal(pillOf(screen.app).textContent, 'Cancelled');
});

test('the status filter requests that status, and a 409 is shown instead of failing silently', async () => {
  const screen = setup((path, options) => {
    if (options?.method === 'PATCH') throw new Error("An order cannot move from 'placed' to 'ready'");
    return path.endsWith('status=delivered') ? [] : [placedOrder];
  });
  screen.setUser(manager);
  location.hash = '#/order-queue';
  await screen.shopping.showOrderQueue();
  await screen.findButton('Mark preparing').fire('click'); await flush();
  assert.match(screen.app.textContent, /cannot move from 'placed' to 'ready'/);
  assert.equal(screen.findButton('Mark preparing').disabled, false);
  await screen.findButton('Delivered').fire('click'); await flush();
  assert.equal(screen.calls.at(-1).path, '/orders/all?status=delivered');
  assert.equal(screen.findButton('Delivered')['aria-pressed'], 'true');
  assert.match(screen.app.textContent, /No delivered orders/);
});
