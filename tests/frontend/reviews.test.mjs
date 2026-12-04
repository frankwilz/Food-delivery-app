import test from 'node:test';
import assert from 'node:assert/strict';
import { createReviews, ratingText } from '../../frontend/reviews.mjs';
import { createShopping } from '../../frontend/shopping.mjs';

class Element {
  constructor(tag, props = {}, children = []) {
    this.tag = tag; this.children = children.flat(); this.events = {}; this.value = '';
    Object.assign(this, props);
  }
  append(...children) { this.children.push(...children.map(child => child instanceof Element ? child : String(child))); }
  addEventListener(name, fn) { this.events[name] = fn; }
  setAttribute(name, value) { this[name] = value; }
  set textContent(value) { this.children = [value]; }
  get textContent() { return this.children.map(child => child instanceof Element ? child.textContent : child).join(' '); }
  querySelectorAll(selector) {
    return this.children.filter(child => child instanceof Element).flatMap(child =>
      [...(selector.split(', ').includes(child.tag) ? [child] : []), ...child.querySelectorAll(selector)]);
  }
  reportValidity() { return this.querySelectorAll('select').every(node => Number(node.value) >= 1 && Number(node.value) <= 5); }
  async fire(name) { if (!this.disabled) await this.events[name]?.({ preventDefault() {} }); }
}
const el = (tag, props, ...children) => new Element(tag, props, children);
const flush = () => new Promise(resolve => setImmediate(resolve));
const order = { id: 7, customer_id: 1, status: 'delivered', restaurant_id: 1,
  items: [{ menu_item_id: 1, name: 'Pizza' }] };
const saved = { id: 1, menu_item_id: 1, order_id: 7, rating: 4, comment: 'Tasty', created_at: '2026-12-04T12:00:00Z' };
const items = [{ id: 1, name: 'Pizza' }, { id: 2, name: 'Salad' }];
function setup(handler) {
  let user = { id: 1, role: 'customer' }, current = true;
  const calls = [];
  const request = async (path, options) => { calls.push({ path, options }); return handler(path, options); };
  const getUser = () => user;
  return { views: createReviews({ el, request, getUser }), request, getUser, calls,
    guard: () => current, leave() { current = false; }, setUser(value) { user = value; } };
}

test('only a customer viewing their own delivered order gets a review form', () => {
  const screen = setup(() => []);
  for (const status of ['placed', 'preparing', 'ready', 'out_for_delivery', 'cancelled']) {
    assert.equal(screen.views.orderSection({ ...order, status }, screen.guard), null);
  }
  assert.equal(screen.views.orderSection({ ...order, customer_id: 2 }, screen.guard), null);
  for (const role of ['manager', 'driver']) {
    screen.setUser({ id: 1, role });
    assert.equal(screen.views.orderSection(order, screen.guard), null);
  }
  assert.equal(screen.calls.length, 0);
});

test('delivered order page connects the review section to the shopping view', async () => {
  globalThis.location = { hash: '#/orders/7' };
  const screen = setup(path => path === '/orders/7' ? { ...order, subtotal: 10, total: 10, created_at: saved.created_at } : []);
  const app = el('main', {});
  const shopping = createShopping({ app, el, request: screen.request, getUser: screen.getUser,
    money: value => '$' + value, navigate() {}, toast() {} });
  await shopping.showOrder(7); await flush();
  assert.match(app.textContent, /How was your food/);
  assert.ok(screen.calls.some(call => call.path === '/orders/7/reviews'));
});

test('a delivered order can be reviewed and ordered again from the same page', async () => {
  globalThis.location = { hash: '#/orders/7' };
  const screen = setup((path, options) => {
    if (path === '/orders/7') return { ...order, subtotal: 10, total: 10, created_at: saved.created_at };
    if (path === '/orders/7/reviews') return options?.method === 'POST' ? saved : [];
    if (path === '/orders/7/reorder') return { added: [{ name: 'Pizza', quantity: 1 }], skipped: [], cart: {} };
    return [];
  });
  const app = el('main', {}), destinations = [];
  const shopping = createShopping({ app, el, request: screen.request, getUser: screen.getUser,
    money: value => '$' + value, navigate: path => destinations.push(path), toast() {} });
  await shopping.showOrder(7); await flush();
  const again = app.querySelectorAll('button').find(button => button.textContent === 'Order again');
  assert.ok(again);
  const form = app.querySelectorAll('form')[0];
  form.querySelectorAll('select')[0].value = '4';
  form.querySelectorAll('textarea')[0].value = 'Tasty';
  await form.fire('submit');
  assert.match(app.textContent, /Your review is saved/);
  await again.fire('click');
  assert.deepEqual(destinations, ['#/cart']);
  assert.deepEqual(screen.calls.filter(call => call.options?.method === 'POST').map(call => call.path),
    ['/orders/7/reviews', '/orders/7/reorder']);
});

test('rating selection is required and POST uses the saved order item; response replaces the form', async () => {
  const screen = setup((path, options) => options?.method === 'POST' ? saved : []);
  const panel = screen.views.orderSection(order, screen.guard); await flush();
  const form = panel.querySelectorAll('form')[0];
  await form.fire('submit');
  assert.equal(screen.calls.length, 1);
  form.querySelectorAll('select')[0].value = '4';
  form.querySelectorAll('textarea')[0].value = '  Tasty  ';
  await form.fire('submit');
  assert.deepEqual(screen.calls[1], { path: '/orders/7/reviews', options: {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ menu_item_id: 1, rating: 4, comment: 'Tasty' }),
  } });
  assert.match(panel.textContent, /Your review is saved/);
  assert.match(panel.textContent, /4 \/ 5/);
  assert.equal(panel.querySelectorAll('select').length, 0);
});

test('saved review shows plain text without another submission form', async () => {
  const malicious = '<img src=x onerror=alert(1)>';
  const screen = setup(() => [{ ...saved, comment: malicious }]);
  const panel = screen.views.orderSection(order, screen.guard); await flush();
  assert.equal(panel.querySelectorAll('form').length, 0);
  assert.equal(panel.querySelectorAll('img').length, 0);
  assert.ok(panel.textContent.includes(malicious));
});

test('load failure offers retry and does not guess that an item is unreviewed', async () => {
  let fail = true;
  const screen = setup(() => { if (fail) throw new Error('Offline'); return [saved]; });
  const panel = screen.views.orderSection(order, screen.guard); await flush();
  assert.match(panel.textContent, /Offline/);
  assert.equal(panel.querySelectorAll('form').length, 0);
  fail = false;
  await panel.querySelectorAll('button')[0].fire('click');
  assert.match(panel.textContent, /Your review/);
});

test('network failure permits retry while a duplicate response reloads the saved review', async () => {
  let count = 0;
  const screen = setup((path, options) => {
    if (options?.method === 'POST') {
      count++;
      if (count === 1) throw new Error('Network unavailable');
      throw Object.assign(new Error('Already reviewed'), { status: 409 });
    }
    return count ? [saved] : [];
  });
  const panel = screen.views.orderSection(order, screen.guard); await flush();
  const form = panel.querySelectorAll('form')[0];
  form.querySelectorAll('select')[0].value = '4';
  await form.fire('submit');
  assert.match(panel.textContent, /Network unavailable/);
  assert.equal(form.querySelectorAll('button')[0].disabled, false);
  await form.fire('submit');
  assert.match(panel.textContent, /Your review/);
  assert.equal(panel.querySelectorAll('form').length, 0);
});

test('late order review response is ignored after navigation or account switch', async () => {
  for (const change of [screen => screen.leave(), screen => screen.setUser({ id: 2, role: 'customer' })]) {
    let resolve;
    const screen = setup(() => new Promise(done => { resolve = done; }));
    const panel = screen.views.orderSection(order, screen.guard);
    const before = panel.textContent;
    change(screen); resolve([saved]); await flush();
    assert.equal(panel.textContent, before);
  }
});

test('menu uses one batch ratings request and handles unrated items separately', async () => {
  const screen = setup(() => [{ menu_item_id: 1, review_count: 2, average_rating: 4.5 }]);
  const nodes = screen.views.menuRatings(1, items, screen.guard); await flush();
  assert.deepEqual(screen.calls, [{ path: '/restaurants/1/ratings', options: { auth: false } }]);
  assert.match(nodes.get(1).textContent, /4.50 \/ 5 \(2 verified reviews\)/);
  assert.match(nodes.get(2).textContent, /No food reviews yet/);
  assert.equal(ratingText({ review_count: 1, average_rating: 4 }), '4.00 / 5 (1 verified review)');
});

test('read reviews paginates and a failed page retries at the same offset', async () => {
  let fail = true;
  const screen = setup(path => {
    if (path.endsWith('/ratings')) return [{ menu_item_id: 1, review_count: 2, average_rating: 4 }];
    if (path.includes('offset=0')) return { reviews: [saved], review_count: 2 };
    if (fail) throw new Error('Try again');
    return { reviews: [{ ...saved, id: 2 }], review_count: 2 };
  });
  const node = screen.views.menuRatings(1, items, screen.guard).get(1); await flush();
  const more = node.querySelectorAll('button')[0];
  await more.fire('click');
  assert.equal(more.textContent, 'Show more reviews');
  await more.fire('click');
  assert.match(node.textContent, /Try again/);
  fail = false; await more.fire('click');
  assert.equal(more.hidden, true);
  assert.equal(node.querySelectorAll('article').length, 2);
  assert.ok(screen.calls[3].path.includes('offset=1'));
});

test('ratings failure offers retry without blocking menu items; late summaries are ignored', async () => {
  let fail = true;
  const screen = setup(() => { if (fail) throw new Error('Offline'); return []; });
  const node = screen.views.menuRatings(1, items, screen.guard).get(1); await flush();
  assert.match(node.textContent, /Food ratings unavailable/);
  fail = false; await node.querySelectorAll('button')[0].fire('click');
  assert.match(node.textContent, /No food reviews yet/);
  let resolve;
  const late = setup(() => new Promise(done => { resolve = done; }));
  const old = late.views.menuRatings(1, items, late.guard).get(1);
  late.leave(); resolve([]); await flush();
  assert.match(old.textContent, /Loading food ratings/);
});
