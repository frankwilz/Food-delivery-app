// Notifications of the signed-in account: the API calls, the unread badge and the polling that keeps
// it current. The API decides what each account may see; this only shows the caller's own list.
import { ROLES, hasRole } from './roles.mjs';

// How often the unread count is refreshed while signed in, the longest wait after repeated errors, and how
// long one count request may take before it counts as an error
export const POLL_INTERVAL_MS = 20000;
export const MAX_BACKOFF_MS = 5 * 60 * 1000;
export const REQUEST_TIMEOUT_MS = 15000;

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
 * `start()` (re)starts it for whoever is signed in now; `stop()` ends it. Only the newest request's answer
 * is used: one that arrives after a later refresh was sent, or after the account changed, is ignored.
 * A request that takes longer than `requestTimeoutMs` is abandoned, so a hung request cannot stop the
 * polling. Errors wait twice as long each time (up to MAX_BACKOFF_MS), and the first success afterwards
 * returns to the normal interval at once. A hidden tab skips its request. Timers are injectable so tests
 * can drive them.
 */
export function createNotificationPoller({
  request, getUser, onCount, intervalMs = POLL_INTERVAL_MS, requestTimeoutMs = REQUEST_TIMEOUT_MS,
  setTimer = setTimeout, clearTimer = clearTimeout, isHidden = () => false,
}) {
  let owner = null;
  let timer = null;
  let failures = 0;
  let latest = 0; // the number of the newest count request; older answers are stale
  let inFlight = null; // aborts the newest count request
  const signedIn = () => getUser()?.id ?? null;
  const current = (account) => owner !== null && owner === account && signedIn() === account;

  function schedule(account) {
    if (!current(account)) return;
    clearTimer(timer);
    timer = setTimer(() => { timer = null; void poll(account); }, Math.min(intervalMs * 2 ** failures, MAX_BACKOFF_MS));
  }

  // The count request, given up (and aborted where possible) after requestTimeoutMs
  function ask() {
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    inFlight = controller;
    const [path, options] = notificationCalls.unreadCount();
    let expiry;
    const expired = new Promise((_, reject) => {
      expiry = setTimer(() => {
        controller?.abort();
        reject(new Error('The unread count took too long.'));
      }, requestTimeoutMs);
    });
    return Promise.race([request(path, controller ? { ...options, signal: controller.signal } : options), expired])
      .finally(() => {
        clearTimer(expiry);
        if (inFlight === controller) inFlight = null;
      });
  }

  // Ask for the count now. Returns it, or null if it failed or no longer applies.
  async function refresh() {
    const account = owner;
    if (account === null) return null;
    const mine = ++latest;
    const stillWanted = () => mine === latest && current(account);
    try {
      const { unread } = await ask();
      if (!stillWanted()) return null;
      const recovering = failures > 0;
      failures = 0;
      onCount(unread);
      // The timer may still hold a wait stretched by the earlier errors (up to MAX_BACKOFF_MS)
      if (recovering) schedule(account);
      return unread;
    } catch (_) {
      if (stillWanted()) failures += 1;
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
    latest += 1;
    inFlight?.abort();
    inFlight = null;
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

/**
 * The header bell: a button with the unread badge, and a dropdown of the caller's notifications.
 *
 * Opening it loads the newest notifications. Clicking one opens its order (or My deliveries) straight
 * away and marks it read meanwhile; "Mark all read" clears the badge. Messages are added as text, never
 * as HTML. The unread count comes from `setCount`, which the poller calls; after marking read the bell
 * updates it at once and then asks `refreshCount` (the poller's refresh) for the server's own count.
 * "Mark all read" waits while the list is loading, so a list fetched before it cannot bring unread rows back.
 */
export function createNotificationBell({ el, request, getUser, navigate, refreshCount = () => {} }) {
  let count = 0;
  let open = false;
  let loaded = [];
  let version = 0; // a list that arrives after the bell was closed, reopened or the account changed is ignored
  let loading = false;
  let marking = false;
  const markingRead = new Set(); // ids whose mark-read request has not finished yet

  const badge = el('span', { class: 'notif-count', 'aria-hidden': 'true', hidden: true });
  const button = el('button', {
    type: 'button', class: 'notif-bell', 'aria-haspopup': 'true', 'aria-expanded': 'false',
    'aria-controls': 'notificationPanel', 'aria-label': 'Notifications',
  }, el('span', { class: 'notif-icon', 'aria-hidden': 'true' }, '\u{1F514}'), badge);
  const readAll = el('button', { type: 'button', class: 'text-link notif-read-all' }, 'Mark all read');
  const list = el('ul', { class: 'notif-list' });
  const message = el('p', { class: 'notif-msg', role: 'status' });
  const panel = el('div', { class: 'notif-panel', id: 'notificationPanel', role: 'region', 'aria-label': 'Notifications', hidden: true },
    el('div', { class: 'notif-head' }, el('strong', {}, 'Notifications'), readAll), message, list);
  const node = el('div', { class: 'notif' }, button, panel);

  function setCount(value) {
    count = Math.max(0, Number(value) || 0);
    badge.textContent = badgeText(count);
    badge.hidden = count === 0;
    button.setAttribute('aria-label', count ? `Notifications, ${count} unread` : 'Notifications');
    syncReadAll();
  }

  function syncReadAll() {
    readAll.disabled = count === 0 || loading || marking;
  }

  function item(notification) {
    const when = new Date(notification.created_at);
    const entry = el('button', { type: 'button', class: 'notif-item' + (notification.is_read ? '' : ' unread') },
      el('span', { class: 'notif-text' }, notification.message),
      el('time', { class: 'notif-time', dateTime: notification.created_at }, when.toLocaleString()));
    entry.addEventListener('click', () => choose(notification));
    return el('li', {}, entry);
  }

  function render() {
    list.textContent = '';
    message.textContent = loaded.length ? '' : 'No notifications yet.';
    list.append(...loaded.map(item));
  }

  async function load() {
    const mine = ++version;
    const account = getUser()?.id;
    loading = true;
    syncReadAll();
    message.className = 'notif-msg';
    message.textContent = 'Loading…';
    list.textContent = '';
    try {
      const notifications = await request(...notificationCalls.list());
      if (mine !== version || getUser()?.id !== account) return;
      // A list fetched while a notification was being marked read may still call it unread
      loaded = notifications.map((notification) => (markingRead.has(notification.id)
        ? { ...notification, is_read: true } : notification));
      render();
    } catch (error) {
      if (mine !== version || getUser()?.id !== account) return;
      message.className = 'notif-msg error';
      message.textContent = 'Could not load notifications (' + error.message + '). ';
      const retry = el('button', { type: 'button', class: 'text-link' }, 'Retry');
      retry.addEventListener('click', load);
      message.append(retry);
    } finally {
      if (mine === version) { loading = false; syncReadAll(); }
    }
  }

  async function choose(notification) {
    const user = getUser();
    const unread = !notification.is_read;
    // Open the order first; marking it read happens meanwhile and should not hold the page up
    const marked = unread
      ? request(...notificationCalls.markRead(notification.id)).then(() => true, () => false)
      : null;
    if (unread) {
      notification.is_read = true;
      markingRead.add(notification.id);
      setCount(count - 1);
    }
    close();
    navigate(linkFor(notification, user));
    if (!marked) return;
    const saved = await marked;
    markingRead.delete(notification.id);
    if (getUser()?.id !== user?.id) return;
    // It may also have been read elsewhere (another tab), so take the server's own count
    refreshCount();
    // It failed but was shown as read in a list opened meanwhile: fetch the list again
    if (!saved && open) void load();
  }

  function show() {
    open = true;
    panel.hidden = false;
    button.setAttribute('aria-expanded', 'true');
    return load();
  }

  function close() {
    open = false;
    version += 1;
    loading = false;
    syncReadAll();
    panel.hidden = true;
    button.setAttribute('aria-expanded', 'false');
  }

  button.addEventListener('click', () => (open ? close() : show()));
  readAll.addEventListener('click', async () => {
    const mine = version;
    const account = getUser()?.id;
    marking = true;
    syncReadAll();
    try {
      await request(...notificationCalls.readAll());
      // Another account signed in meanwhile: leave its badge and list alone
      if (getUser()?.id !== account) return;
      setCount(0);
      refreshCount();
      if (mine === version) {
        loaded = loaded.map((notification) => ({ ...notification, is_read: true }));
        render();
      } else if (open) {
        // The bell was reopened or reloaded meanwhile, so the list on show may predate this: fetch it again
        void load();
      }
    } catch (error) {
      if (mine !== version || getUser()?.id !== account) return;
      message.className = 'notif-msg error';
      message.textContent = 'Could not mark them read (' + error.message + ').';
    } finally {
      marking = false;
      syncReadAll();
    }
  });

  // Forget the previous account's list (e.g. on sign-out)
  function reset() {
    close();
    marking = false;
    markingRead.clear();
    loaded = [];
    list.textContent = '';
    setCount(0);
  }

  setCount(0);
  // Whether a click happened inside the bell. The event's path is used because a clicked button (e.g. Retry)
  // may already have been removed from the page by the time the click reaches the document.
  const containsEvent = (event) => (event.composedPath?.() ?? []).includes(node) || Boolean(node.contains?.(event.target));

  return { node, setCount, open: show, close, reset, isOpen: () => open, containsEvent };
}
