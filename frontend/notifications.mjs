// Notifications of the signed-in account: the API calls, the unread badge and the polling that keeps
// it current. The API decides what each account may see; this only shows the caller's own list.
import { ROLES, hasRole } from './roles.mjs';

// How often the unread count is refreshed while signed in, and the longest wait after repeated errors
export const POLL_INTERVAL_MS = 20000;
export const MAX_BACKOFF_MS = 5 * 60 * 1000;

// The four notification calls, as request paths and options for the shared API client
export const notificationCalls = Object.freeze({
  list: (unreadOnly = false) => ['/notifications' + (unreadOnly ? '?unread=true' : ''), undefined],
  unreadCount: () => ['/notifications/unread-count', undefined],
  markRead: (id) => ['/notifications/' + encodeURIComponent(id) + '/read', { method: 'PATCH' }],
  readAll: () => ['/notifications/read-all', { method: 'POST' }],
});

// The badge shows nothing at zero and stops counting at 9
export const badgeText = (count) => (!(count > 0) ? '' : count > 9 ? '9+' : String(count));

// Where clicking a notification goes: drivers have no single-delivery page, so they open My deliveries
export const linkFor = (notification, user) => (hasRole(user, ROLES.DRIVER)
  ? '#/deliveries'
  : '#/orders/' + encodeURIComponent(notification.order_id));

/**
 * Refreshes the unread count every `intervalMs` while an account is signed in.
 *
 * `start()` (re)starts it for whoever is signed in now; `stop()` ends it. A response that arrives
 * after the account changed is ignored. Errors wait twice as long each time (up to MAX_BACKOFF_MS),
 * and a hidden tab skips its request. Timers are injectable so tests can drive them.
 */
export function createNotificationPoller({
  request, getUser, onCount, intervalMs = POLL_INTERVAL_MS,
  setTimer = setTimeout, clearTimer = clearTimeout, isHidden = () => false,
}) {
  let owner = null;
  let timer = null;
  let failures = 0;
  const signedIn = () => getUser()?.id ?? null;
  const current = (account) => owner !== null && owner === account && signedIn() === account;

  function schedule(account) {
    if (!current(account)) return;
    clearTimer(timer);
    timer = setTimer(() => { timer = null; void poll(account); }, Math.min(intervalMs * 2 ** failures, MAX_BACKOFF_MS));
  }

  // Ask for the count now. Returns it, or null if it failed or no longer applies.
  async function refresh() {
    const account = owner;
    if (account === null) return null;
    try {
      const { unread } = await request(...notificationCalls.unreadCount());
      if (!current(account)) return null;
      failures = 0;
      onCount(unread);
      return unread;
    } catch (_) {
      if (current(account)) failures += 1;
      return null;
    }
  }

  async function poll(account) {
    if (!current(account)) return;
    if (!isHidden()) await refresh();
    schedule(account);
  }

  function stop() {
    owner = null;
    failures = 0;
    clearTimer(timer);
    timer = null;
  }

  function start() {
    const account = signedIn();
    if (account === null) { stop(); return; }
    if (owner === account) return;
    stop();
    owner = account;
    void poll(account);
  }

  return { start, stop, refresh, isRunning: () => owner !== null };
}
