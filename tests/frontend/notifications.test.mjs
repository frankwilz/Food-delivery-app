import test from 'node:test';
import assert from 'node:assert/strict';
import {
  MAX_BACKOFF_MS, POLL_INTERVAL_MS, badgeText, createNotificationBell, createNotificationPoller, linkFor,
  notificationCalls,
} from '../../frontend/notifications.mjs';

const flush = () => new Promise(resolve => setImmediate(resolve));

// Timers that only run when the test says so
function fakeTimers() {
  const pending = new Map();
  let next = 1;
  return {
    setTimer(fn, ms) { const id = next++; pending.set(id, { fn, ms }); return id; },
    clearTimer(id) { pending.delete(id); },
    delays: () => [...pending.values()].map(timer => timer.ms),
    async runAll() {
      const due = [...pending.entries()];
      pending.clear();
      for (const [, timer] of due) timer.fn();
      await flush();
    },
  };
}

function setup({ respond = () => ({ unread: 2 }), hidden = false } = {}) {
  let user = { id: 2, role: 'customer' };
  const counts = [], calls = [], timers = fakeTimers();
  const poller = createNotificationPoller({
    request: async (path, options) => { calls.push({ path, options }); return respond(path, calls.length); },
    getUser: () => user, onCount: count => counts.push(count),
    setTimer: timers.setTimer, clearTimer: timers.clearTimer, isHidden: () => hidden,
  });
  return { poller, counts, calls, timers, setUser(value) { user = value; }, hide(value) { hidden = value; } };
}

test('notification calls use the four endpoints', () => {
  assert.deepEqual(notificationCalls.list(), ['/notifications', undefined]);
  assert.deepEqual(notificationCalls.list(true), ['/notifications?unread=true', undefined]);
  assert.deepEqual(notificationCalls.unreadCount(), ['/notifications/unread-count', undefined]);
  assert.deepEqual(notificationCalls.markRead(7), ['/notifications/7/read', { method: 'PATCH' }]);
  assert.deepEqual(notificationCalls.readAll(), ['/notifications/read-all', { method: 'POST' }]);
});

test('the badge is empty at zero and stops counting at 9', () => {
  assert.deepEqual([0, 1, 9, 10, 250, undefined, null, -1].map(badgeText), ['', '1', '9', '9+', '9+', '', '', '']);
});

test('a notification opens the order, or My deliveries for a driver', () => {
  const notification = { order_id: 12, delivery_id: 3 };
  assert.equal(linkFor(notification, { role: 'customer' }), '#/orders/12');
  assert.equal(linkFor(notification, { role: 'manager' }), '#/orders/12');
  assert.equal(linkFor(notification, { role: 'driver' }), '#/deliveries');
});

test('the poller asks straight away, then every interval', async () => {
  const screen = setup();
  screen.poller.start(); await flush();
  assert.deepEqual(screen.calls.map(call => call.path), ['/notifications/unread-count']);
  assert.deepEqual(screen.counts, [2]);
  assert.deepEqual(screen.timers.delays(), [POLL_INTERVAL_MS]);
  await screen.timers.runAll();
  assert.equal(screen.calls.length, 2);
  assert.deepEqual(screen.timers.delays(), [POLL_INTERVAL_MS]);
  // Starting again for the same account does not add a second loop
  screen.poller.start(); await flush();
  assert.equal(screen.calls.length, 2);
  assert.equal(screen.timers.delays().length, 1);
});

test('signing out stops the poller and nothing more is requested', async () => {
  const screen = setup();
  screen.poller.start(); await flush();
  screen.setUser(null);
  screen.poller.start();
  assert.equal(screen.poller.isRunning(), false);
  assert.deepEqual(screen.timers.delays(), []);
  await screen.timers.runAll();
  assert.equal(screen.calls.length, 1);
});

test('nothing is polled while signed out', async () => {
  const screen = setup();
  screen.setUser(null);
  screen.poller.start(); await flush();
  assert.equal(screen.calls.length, 0);
  assert.equal(await screen.poller.refresh(), null);
});

test('a count that arrives after the account changed is ignored', async () => {
  let release;
  const screen = setup({ respond: () => new Promise(resolve => { release = () => resolve({ unread: 5 }); }) });
  screen.poller.start(); await flush();
  screen.setUser({ id: 1, role: 'customer' });
  release(); await flush();
  assert.deepEqual(screen.counts, []);
  assert.deepEqual(screen.timers.delays(), []);
});

test('a new account restarts polling for that account', async () => {
  const screen = setup();
  screen.poller.start(); await flush();
  screen.setUser({ id: 5, role: 'driver' });
  screen.poller.start(); await flush();
  assert.equal(screen.calls.length, 2);
  assert.deepEqual(screen.timers.delays(), [POLL_INTERVAL_MS]);
});

test('errors back off, and a success resets the wait', async () => {
  let failing = true;
  const screen = setup({ respond: () => { if (failing) throw new Error('offline'); return { unread: 1 }; } });
  screen.poller.start(); await flush();
  assert.deepEqual(screen.timers.delays(), [POLL_INTERVAL_MS * 2]);
  await screen.timers.runAll();
  assert.deepEqual(screen.timers.delays(), [POLL_INTERVAL_MS * 4]);
  for (let i = 0; i < 10; i++) await screen.timers.runAll();
  assert.deepEqual(screen.timers.delays(), [MAX_BACKOFF_MS]);
  failing = false;
  await screen.timers.runAll();
  assert.deepEqual(screen.counts, [1]);
  assert.deepEqual(screen.timers.delays(), [POLL_INTERVAL_MS]);
});

test('a hidden tab skips its request but keeps the schedule', async () => {
  const screen = setup({ hidden: true });
  screen.poller.start(); await flush();
  assert.equal(screen.calls.length, 0);
  assert.deepEqual(screen.timers.delays(), [POLL_INTERVAL_MS]);
  screen.hide(false);
  await screen.timers.runAll();
  assert.equal(screen.calls.length, 1);
});

test('refresh asks now, for example after an action', async () => {
  const screen = setup();
  screen.poller.start(); await flush();
  assert.equal(await screen.poller.refresh(), 2);
  assert.deepEqual(screen.counts, [2, 2]);
});


// --- The bell, with a small fake DOM like tests/frontend/reviews.test.mjs ---

class Element {
  constructor(tag, props = {}, children = []) {
    this.tag = tag; this.events = {}; this.children = [];
    Object.assign(this, props);
    this.append(...children.flat());
  }
  append(...children) { this.children.push(...children.map(child => child instanceof Element ? child : String(child))); }
  addEventListener(name, fn) { this.events[name] = fn; }
  setAttribute(name, value) { this[name] = value; }
  set textContent(value) { this.children = value === '' ? [] : [String(value)]; }
  get textContent() { return this.children.map(child => child instanceof Element ? child.textContent : child).join(' '); }
  all(predicate) {
    return this.children.filter(child => child instanceof Element)
      .flatMap(child => [...(predicate(child) ? [child] : []), ...child.all(predicate)]);
  }
  byClass(name) { return this.all(child => String(child.class || '').split(' ').includes(name)); }
  async fire(name) { if (!this.disabled) await this.events[name]?.({ preventDefault() {} }); }
}
const el = (tag, props, ...children) => new Element(tag, props, children);

const NOTES = Object.freeze([
  { id: 2, order_id: 12, message: 'Your order #12 is on its way.', created_at: '2026-12-04T12:00:00Z', is_read: false },
  { id: 1, order_id: 12, message: '<img src=x onerror=alert(1)>', created_at: '2026-12-04T11:00:00Z', is_read: true },
].map(Object.freeze));

function bellSetup(handler = () => NOTES.map(note => ({ ...note }))) {
  let user = { id: 2, role: 'customer' };
  const calls = [], visited = [], refreshes = [];
  const bell = createNotificationBell({
    el, getUser: () => user, navigate: hash => visited.push(hash), refreshCount: () => refreshes.push(true),
    request: async (path, options) => { calls.push({ path, options }); return handler(path, options); },
  });
  const [button, panel] = bell.node.children;
  return { bell, button, panel, calls, visited, refreshes, setUser(value) { user = value; } };
}

test('the bell badge shows the unread count and labels the button', () => {
  const { bell, button } = bellSetup();
  const badge = button.byClass('notif-count')[0];
  assert.equal(badge.hidden, true);
  assert.equal(button['aria-label'], 'Notifications');
  bell.setCount(3);
  assert.equal(badge.textContent, '3');
  assert.equal(badge.hidden, false);
  assert.equal(button['aria-label'], 'Notifications, 3 unread');
  bell.setCount(42);
  assert.equal(badge.textContent, '9+');
});

test('opening the bell loads the list; messages are plain text', async () => {
  const { button, panel, calls } = bellSetup();
  assert.equal(panel.hidden, true);
  await button.fire('click'); await flush();
  assert.equal(panel.hidden, false);
  assert.equal(button['aria-expanded'], 'true');
  assert.deepEqual(calls.map(call => call.path), ['/notifications']);
  const items = panel.byClass('notif-item');
  assert.equal(items.length, 2);
  assert.match(items[0].class, /unread/);
  assert.doesNotMatch(items[1].class, /unread/);
  // The text is a string child, never parsed as HTML
  assert.ok(items[1].byClass('notif-text')[0].children.includes('<img src=x onerror=alert(1)>'));
  await button.fire('click');
  assert.equal(panel.hidden, true);
  assert.equal(button['aria-expanded'], 'false');
});

test('an empty list says so', async () => {
  const { bell, panel } = bellSetup(() => []);
  await bell.open(); await flush();
  assert.match(panel.textContent, /No notifications yet/);
});

test('clicking an unread notification marks it read, closes the bell and opens the order', async () => {
  const { bell, panel, calls, visited } = bellSetup((path, options) => options?.method === 'PATCH' ? {}
    : NOTES.map(note => ({ ...note })));
  bell.setCount(1);
  await bell.open(); await flush();
  await panel.byClass('notif-item')[0].fire('click');
  assert.deepEqual(calls[1], { path: '/notifications/2/read', options: { method: 'PATCH' } });
  assert.deepEqual(visited, ['#/orders/12']);
  assert.equal(bell.isOpen(), false);
  assert.equal(bell.node.children[0].byClass('notif-count')[0].hidden, true);
});

test('a read notification only navigates; a driver goes to My deliveries', async () => {
  const { bell, panel, calls, visited, setUser } = bellSetup();
  setUser({ id: 5, role: 'driver' });
  await bell.open(); await flush();
  await panel.byClass('notif-item')[1].fire('click');
  assert.equal(calls.length, 1);
  assert.deepEqual(visited, ['#/deliveries']);
});

test('if marking read fails the order still opens', async () => {
  const { bell, panel, visited } = bellSetup((path, options) => {
    if (options?.method === 'PATCH') throw new Error('offline');
    return NOTES.map(note => ({ ...note }));
  });
  await bell.open(); await flush();
  await panel.byClass('notif-item')[0].fire('click');
  assert.deepEqual(visited, ['#/orders/12']);
});

test('mark all read clears the badge and every unread mark', async () => {
  const { bell, panel, calls } = bellSetup((path, options) => options?.method === 'POST' ? { marked_read: 1 }
    : NOTES.map(note => ({ ...note })));
  bell.setCount(1);
  await bell.open(); await flush();
  await panel.byClass('notif-read-all')[0].fire('click');
  assert.deepEqual(calls[1], { path: '/notifications/read-all', options: { method: 'POST' } });
  assert.equal(panel.byClass('unread').length, 0);
  assert.equal(panel.byClass('notif-read-all')[0].disabled, true);
});

test('a load error offers a retry', async () => {
  let fail = true;
  const { bell, panel } = bellSetup(() => { if (fail) throw new Error('503 Down'); return NOTES; });
  await bell.open(); await flush();
  assert.match(panel.textContent, /Could not load notifications \(503 Down\)/);
  fail = false;
  await panel.all(child => child.textContent === 'Retry')[0].fire('click'); await flush();
  assert.equal(panel.byClass('notif-item').length, 2);
});

test("a list that arrives after the account changed is not shown", async () => {
  let release;
  const { bell, panel, setUser } = bellSetup(() => new Promise(resolve => { release = () => resolve(NOTES); }));
  const opening = bell.open(); await flush();
  setUser({ id: 1, role: 'customer' });
  release(); await opening;
  assert.equal(panel.byClass('notif-item').length, 0);
});

test('reset forgets the previous account', async () => {
  const { bell, panel } = bellSetup();
  bell.setCount(2);
  await bell.open(); await flush();
  bell.reset();
  assert.equal(bell.isOpen(), false);
  assert.equal(panel.byClass('notif-item').length, 0);
  assert.equal(bell.node.children[0].byClass('notif-count')[0].hidden, true);
});


test('marking read also asks the server for the real count', async () => {
  const { bell, panel, refreshes } = bellSetup((path, options) => options?.method ? {} : NOTES.map(note => ({ ...note })));
  bell.setCount(1);
  await bell.open(); await flush();
  await panel.byClass('notif-item')[0].fire('click');
  assert.equal(refreshes.length, 1);
  bell.setCount(1);
  await bell.open(); await flush();
  await panel.byClass('notif-read-all')[0].fire('click');
  assert.equal(refreshes.length, 2);
});

test('mark all read that finishes after the account changed leaves the new account alone', async () => {
  let release;
  const { bell, panel, setUser } = bellSetup((path, options) => options?.method === 'POST'
    ? new Promise(resolve => { release = () => resolve({ marked_read: 1 }); }) : NOTES.map(note => ({ ...note })));
  bell.setCount(1);
  await bell.open(); await flush();
  const clicking = panel.byClass('notif-read-all')[0].fire('click'); await flush();
  setUser({ id: 1, role: 'customer' });
  bell.setCount(4);
  release(); await clicking;
  assert.equal(bell.node.children[0].byClass('notif-count')[0].textContent, '4');
});

test('a click on a button already removed from the bell still counts as inside it', () => {
  const { bell } = bellSetup();
  const detached = el('button', {});
  assert.equal(bell.containsEvent({ target: detached, composedPath: () => [detached, bell.node] }), true);
  assert.equal(bell.containsEvent({ target: detached, composedPath: () => [detached] }), false);
  assert.equal(bell.containsEvent({ target: detached }), false);
});
