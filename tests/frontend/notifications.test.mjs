import test from 'node:test';
import assert from 'node:assert/strict';
import {
  MAX_BACKOFF_MS, POLL_INTERVAL_MS, REQUEST_TIMEOUT_MS, badgeText, createNotificationBell, createNotificationPoller, linkFor,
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


// A response the test releases (or fails) when it chooses
function deferred() {
  let resolve, reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

test('an older count that arrives after a newer one is ignored', async () => {
  const answers = [];
  const screen = setup({ respond: () => { const answer = deferred(); answers.push(answer); return answer.promise; } });
  screen.poller.start(); await flush();
  const newer = screen.poller.refresh(); await flush();
  answers[1].resolve({ unread: 0 });
  assert.equal(await newer, 0);
  answers[0].resolve({ unread: 5 }); await flush();
  assert.deepEqual(screen.counts, [0]);
});

test('an older request that fails after a newer success does not back off', async () => {
  const answers = [];
  const screen = setup({ respond: () => { const answer = deferred(); answers.push(answer); return answer.promise; } });
  screen.poller.start(); await flush();
  const newer = screen.poller.refresh(); await flush();
  answers[1].resolve({ unread: 3 }); await newer;
  answers[0].reject(new Error('offline')); await flush();
  assert.deepEqual(screen.counts, [3]);
  assert.deepEqual(screen.timers.delays(), [POLL_INTERVAL_MS]);
});

test('signing out aborts the count request on its way', async () => {
  const screen = setup({ respond: () => new Promise(() => {}) });
  screen.poller.start(); await flush();
  screen.poller.stop();
  assert.equal(screen.calls[0].options.signal.aborted, true);
});

test('a count from before signing out and back in is ignored', async () => {
  const answers = [];
  const screen = setup({ respond: () => { const answer = deferred(); answers.push(answer); return answer.promise; } });
  screen.poller.start(); await flush();
  screen.poller.stop();
  screen.poller.start(); await flush();
  answers[0].resolve({ unread: 9 }); await flush();
  assert.deepEqual(screen.counts, []);
  answers[1].resolve({ unread: 1 }); await flush();
  assert.deepEqual(screen.counts, [1]);
});

test('a request that never answers is given up, aborted, and polling carries on', async () => {
  const screen = setup({ respond: (path, n) => n === 1 ? new Promise(() => {}) : { unread: 4 } });
  screen.poller.start(); await flush();
  assert.deepEqual(screen.timers.delays(), [REQUEST_TIMEOUT_MS]);
  await screen.timers.runAll();
  assert.equal(screen.calls[0].options.signal.aborted, true);
  assert.deepEqual(screen.timers.delays(), [POLL_INTERVAL_MS * 2]);
  await screen.timers.runAll();
  assert.deepEqual(screen.counts, [4]);
  assert.deepEqual(screen.timers.delays(), [POLL_INTERVAL_MS]);
});

test('a success after long backoff returns to the normal interval straight away', async () => {
  let failing = true;
  const screen = setup({ respond: () => { if (failing) throw new Error('offline'); return { unread: 1 }; } });
  screen.poller.start(); await flush();
  for (let i = 0; i < 10; i++) await screen.timers.runAll();
  assert.deepEqual(screen.timers.delays(), [MAX_BACKOFF_MS]);
  // The server is back; a refresh from navigating succeeds before the long wait is over
  failing = false;
  assert.equal(await screen.poller.refresh(), 1);
  assert.deepEqual(screen.timers.delays(), [POLL_INTERVAL_MS]);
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
  assert.equal(refreshes.length, 2); // opening, then marking read
  bell.setCount(1);
  await bell.open(); await flush();
  await panel.byClass('notif-read-all')[0].fire('click');
  assert.equal(refreshes.length, 4);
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

test('mark all read waits until a loading list has arrived', async () => {
  const list = deferred();
  const { bell, panel, calls } = bellSetup((path, options) => options?.method === 'POST' ? { marked_read: 1 } : list.promise);
  bell.setCount(1);
  const opening = bell.open(); await flush();
  const readAll = panel.byClass('notif-read-all')[0];
  assert.equal(readAll.disabled, true);
  await readAll.fire('click');
  assert.deepEqual(calls.map(call => call.options?.method), [undefined]);
  list.resolve(NOTES.map(note => ({ ...note }))); await opening;
  assert.equal(readAll.disabled, false);
  await readAll.fire('click');
  assert.equal(panel.byClass('unread').length, 0);
  assert.equal(readAll.disabled, true);
});

test('a list reloaded while mark all read is on its way is fetched again afterwards', async () => {
  const post = deferred();
  let serverRead = false;
  const { bell, panel, calls } = bellSetup((path, options) => {
    if (options?.method === 'POST') return post.promise.then(() => { serverRead = true; return { marked_read: 1 }; });
    return NOTES.map(note => ({ ...note, is_read: note.is_read || serverRead }));
  });
  bell.setCount(1);
  await bell.open(); await flush();
  const clicking = panel.byClass('notif-read-all')[0].fire('click'); await flush();
  // Closed and reopened before the POST finished: this list was read before it
  bell.close();
  await bell.open(); await flush();
  assert.equal(panel.byClass('unread').length, 1);
  post.resolve(); await clicking; await flush();
  assert.deepEqual(calls.map(call => call.options?.method ?? 'GET'), ['GET', 'POST', 'GET', 'GET']);
  assert.equal(panel.byClass('unread').length, 0);
  assert.equal(bell.node.children[0].byClass('notif-count')[0].hidden, true);
});

test('mark all read cannot be sent twice while the first is on its way', async () => {
  const post = deferred();
  const { bell, panel, calls } = bellSetup((path, options) => options?.method === 'POST' ? post.promise
    : NOTES.map(note => ({ ...note })));
  bell.setCount(2);
  await bell.open(); await flush();
  const readAll = panel.byClass('notif-read-all')[0];
  const clicking = readAll.fire('click'); await flush();
  bell.setCount(3); // a poll arrives meanwhile
  assert.equal(readAll.disabled, true);
  await readAll.fire('click');
  post.resolve({ marked_read: 2 }); await clicking;
  assert.equal(calls.filter(call => call.options?.method === 'POST').length, 1);
});

test('clicking a notification opens the order without waiting for it to be marked read', async () => {
  const patch = deferred();
  const { bell, panel, visited, refreshes } = bellSetup((path, options) => options?.method === 'PATCH' ? patch.promise
    : NOTES.map(note => ({ ...note })));
  bell.setCount(2);
  await bell.open(); await flush();
  const clicking = panel.byClass('notif-item')[0].fire('click'); await flush();
  assert.deepEqual(visited, ['#/orders/12']);
  assert.equal(bell.isOpen(), false);
  assert.equal(bell.node.children[0].byClass('notif-count')[0].textContent, '1');
  assert.equal(refreshes.length, 1); // only the one from opening
  patch.resolve({}); await clicking;
  assert.equal(refreshes.length, 2);
});

test('if marking read fails the server count is asked for again', async () => {
  const { bell, panel, visited, refreshes } = bellSetup((path, options) => {
    if (options?.method === 'PATCH') throw new Error('offline');
    return NOTES.map(note => ({ ...note }));
  });
  bell.setCount(1);
  await bell.open(); await flush();
  await panel.byClass('notif-item')[0].fire('click');
  assert.deepEqual(visited, ['#/orders/12']);
  assert.equal(refreshes.length, 2);
});

test('a list reopened while a notification is being marked read shows it read', async () => {
  const patch = deferred();
  const { bell, panel } = bellSetup((path, options) => options?.method === 'PATCH' ? patch.promise
    : NOTES.map(note => ({ ...note })));
  bell.setCount(1);
  await bell.open(); await flush();
  const clicking = panel.byClass('notif-item')[0].fire('click'); await flush();
  // The server has not applied the PATCH yet, so this list still calls it unread
  await bell.open(); await flush();
  assert.equal(panel.byClass('unread').length, 0);
  patch.resolve({}); await clicking;
  assert.equal(panel.byClass('unread').length, 0);
});

test('a list requested before marking read finished, that arrives after it, is fetched again', async () => {
  const patch = deferred();
  const lists = [];
  let serverRead = false;
  const { bell, panel, calls } = bellSetup((path, options) => {
    if (options?.method === 'PATCH') return patch.promise.then(() => { serverRead = true; return {}; });
    if (lists.length === 0) { lists.push(null); return NOTES.map(note => ({ ...note })); }
    // Later lists are held back; each answers with what the server held when it was asked
    const answer = deferred();
    const snapshot = NOTES.map(note => ({ ...note, is_read: note.is_read || serverRead }));
    lists.push(() => answer.resolve(snapshot));
    return answer.promise;
  });
  bell.setCount(1);
  await bell.open(); await flush();
  const clicking = panel.byClass('notif-item')[0].fire('click'); await flush();
  const reopening = bell.open(); await flush();
  // The PATCH finishes first, then the list that was asked for before it
  patch.resolve(); await clicking; await flush();
  lists[1](); await reopening; await flush();
  assert.equal(panel.byClass('notif-item').length, 0); // that older list was dropped
  assert.deepEqual(calls.map(call => call.options?.method ?? 'GET'), ['GET', 'PATCH', 'GET', 'GET']);
  lists[2](); await flush();
  assert.equal(panel.byClass('notif-item').length, 2);
  assert.equal(panel.byClass('unread').length, 0);
  assert.equal(panel.byClass('notif-read-all')[0].disabled, true);
});

test('if marking read fails while the bell is open again, the list is fetched again', async () => {
  const patch = deferred();
  const { bell, panel, calls } = bellSetup((path, options) => options?.method === 'PATCH' ? patch.promise
    : NOTES.map(note => ({ ...note })));
  bell.setCount(1);
  await bell.open(); await flush();
  const clicking = panel.byClass('notif-item')[0].fire('click'); await flush();
  await bell.open(); await flush();
  patch.reject(new Error('offline')); await clicking; await flush();
  assert.deepEqual(calls.map(call => call.options?.method ?? 'GET'), ['GET', 'PATCH', 'GET', 'GET']);
  assert.equal(panel.byClass('unread').length, 1);
});

test('a mark read that finishes after the account changed leaves the new account alone', async () => {
  const patch = deferred();
  const { bell, panel, visited, refreshes, setUser } = bellSetup((path, options) => options?.method === 'PATCH'
    ? patch.promise : NOTES.map(note => ({ ...note })));
  bell.setCount(1);
  await bell.open(); await flush();
  const clicking = panel.byClass('notif-item')[0].fire('click'); await flush();
  assert.deepEqual(visited, ['#/orders/12']);
  setUser({ id: 1, role: 'customer' });
  bell.reset();
  bell.setCount(4);
  patch.resolve({}); await clicking;
  assert.equal(refreshes.length, 1); // only the one from opening
  assert.equal(bell.node.children[0].byClass('notif-count')[0].textContent, '4');
});

test('opening the bell also asks for the unread count, so it matches the list', async () => {
  const { bell, refreshes } = bellSetup();
  await bell.open(); await flush();
  assert.equal(refreshes.length, 1);
});

test('a mark all read that never answers stops blocking the button once the bell is closed', async () => {
  const { bell, panel, calls } = bellSetup((path, options) => options?.method === 'POST' ? new Promise(() => {})
    : NOTES.map(note => ({ ...note })));
  bell.setCount(1);
  await bell.open(); await flush();
  const readAll = panel.byClass('notif-read-all')[0];
  void readAll.fire('click'); await flush();
  assert.equal(readAll.disabled, true);
  bell.close();
  await bell.open(); await flush();
  assert.equal(readAll.disabled, false);
  void readAll.fire('click'); await flush();
  assert.equal(calls.filter(call => call.options?.method === 'POST').length, 2);
});

test('an older mark all read finishing does not unblock a newer one still on its way', async () => {
  const posts = [];
  const { bell, panel, calls } = bellSetup((path, options) => {
    if (options?.method !== 'POST') return NOTES.map(note => ({ ...note }));
    const answer = deferred(); posts.push(answer); return answer.promise;
  });
  bell.setCount(1);
  await bell.open(); await flush();
  const readAll = panel.byClass('notif-read-all')[0];
  const first = readAll.fire('click'); await flush();
  bell.close();
  await bell.open(); await flush();
  const second = readAll.fire('click'); await flush();
  posts[0].resolve({ marked_read: 1 }); await first; await flush();
  bell.setCount(1); // a poll arrives
  assert.equal(readAll.disabled, true);
  await readAll.fire('click');
  assert.equal(calls.filter(call => call.options?.method === 'POST').length, 2);
  posts[1].resolve({ marked_read: 0 }); await second;
});

test('signing back in to the same account while marking read still shows it read', async () => {
  const patch = deferred();
  const { bell, panel } = bellSetup((path, options) => options?.method === 'PATCH' ? patch.promise
    : NOTES.map(note => ({ ...note })));
  bell.setCount(1);
  await bell.open(); await flush();
  const clicking = panel.byClass('notif-item')[0].fire('click'); await flush();
  bell.reset(); // signed out and back in as the same account
  await bell.open(); await flush();
  assert.equal(panel.byClass('unread').length, 0);
  patch.resolve({}); await clicking;
  assert.equal(panel.byClass('unread').length, 0);
});
