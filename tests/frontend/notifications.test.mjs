import test from 'node:test';
import assert from 'node:assert/strict';
import {
  MAX_BACKOFF_MS, POLL_INTERVAL_MS, badgeText, createNotificationPoller, linkFor, notificationCalls,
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
