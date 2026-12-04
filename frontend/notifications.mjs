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

/**
 * The header bell: a button with the unread badge, and a dropdown of the caller's notifications.
 *
 * Opening it loads the newest notifications. Clicking one marks it read and opens its order (or My
 * deliveries); "Mark all read" clears the badge. Messages are added as text, never as HTML. The
 * unread count comes from `setCount`, which the poller calls; after marking read the bell updates it at
 * once and then asks `refreshCount` (the poller's refresh) for the server's own count.
 */
export function createNotificationBell({ el, request, getUser, navigate, refreshCount = () => {} }) {
  let count = 0;
  let open = false;
  let loaded = [];
  let version = 0; // a list that arrives after the bell was closed, reopened or the account changed is ignored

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
    readAll.disabled = count === 0;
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
    message.className = 'notif-msg';
    message.textContent = 'Loading…';
    list.textContent = '';
    try {
      const notifications = await request(...notificationCalls.list());
      if (mine !== version || getUser()?.id !== account) return;
      loaded = notifications;
      render();
    } catch (error) {
      if (mine !== version || getUser()?.id !== account) return;
      message.className = 'notif-msg error';
      message.textContent = 'Could not load notifications (' + error.message + '). ';
      const retry = el('button', { type: 'button', class: 'text-link' }, 'Retry');
      retry.addEventListener('click', load);
      message.append(retry);
    }
  }

  async function choose(notification) {
    const user = getUser();
    if (!notification.is_read) {
      try {
        await request(...notificationCalls.markRead(notification.id));
        if (getUser()?.id !== user?.id) return;
        notification.is_read = true;
        setCount(count - 1);
        // It may already have been read elsewhere (another tab), so take the server's count too
        refreshCount();
      } catch (_) { /* Opening the order matters more; the poller corrects the count. */ }
    }
    if (getUser()?.id !== user?.id) return;
    close();
    navigate(linkFor(notification, user));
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
    panel.hidden = true;
    button.setAttribute('aria-expanded', 'false');
  }

  button.addEventListener('click', () => (open ? close() : show()));
  readAll.addEventListener('click', async () => {
    const mine = version;
    const account = getUser()?.id;
    readAll.disabled = true;
    try {
      await request(...notificationCalls.readAll());
      // The bell was closed or another account signed in meanwhile: leave the new state alone
      if (mine !== version || getUser()?.id !== account) return;
      loaded = loaded.map((notification) => ({ ...notification, is_read: true }));
      setCount(0);
      render();
      refreshCount();
    } catch (error) {
      if (mine !== version || getUser()?.id !== account) return;
      message.className = 'notif-msg error';
      message.textContent = 'Could not mark them read (' + error.message + ').';
      readAll.disabled = count === 0;
    }
  });

  // Forget the previous account's list (e.g. on sign-out)
  function reset() {
    close();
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
