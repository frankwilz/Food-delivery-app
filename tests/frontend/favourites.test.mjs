import test from 'node:test';
import assert from 'node:assert/strict';
import { FAVOURITES_FILTER, createFavourites, favouriteCalls } from '../../frontend/favourites.mjs';

const boston = { id: 1, name: 'Boston Pizza' };
const taco = { id: 2, name: 'Taco Bell' };

function setup(handler) {
  const calls = [];
  let user = { id: 1 };
  const favourites = createFavourites({
    request: async (path, options) => { calls.push({ path, options }); return handler(path, options); },
    getUser: () => user,
  });
  return { favourites, calls, signIn(value) { user = value; } };
}

test('favourites calls use the /customers/me/favourites endpoints', () => {
  assert.deepEqual(favouriteCalls.list(), ['/customers/me/favourites', undefined]);
  assert.deepEqual(favouriteCalls.save(3), ['/customers/me/favourites/3', { method: 'PUT' }]);
  assert.deepEqual(favouriteCalls.remove(3), ['/customers/me/favourites/3', { method: 'DELETE' }]);
  assert.equal(FAVOURITES_FILTER, 'Favourites');
});

test('load keeps the ids the API returned, in its order', async () => {
  const screen = setup(() => [taco, boston]);
  assert.deepEqual(await screen.favourites.load(), [2, 1]);
  assert.equal(screen.favourites.has(1), true);
  assert.equal(screen.favourites.has('2'), true);
  assert.equal(screen.favourites.has(3), false);
});

test('toggle saves an unsaved restaurant and removes a saved one, following the API', async () => {
  let saved = [];
  const screen = setup((path, options) => {
    if (options?.method === 'PUT') saved = [boston];
    if (options?.method === 'DELETE') saved = [];
    return saved;
  });
  await screen.favourites.load();
  assert.equal(await screen.favourites.toggle(1), true);
  assert.deepEqual(screen.calls.at(-1), { path: '/customers/me/favourites/1', options: { method: 'PUT' } });
  assert.equal(await screen.favourites.toggle(1), false);
  assert.deepEqual(screen.calls.at(-1), { path: '/customers/me/favourites/1', options: { method: 'DELETE' } });
});

test('signed out: nothing is requested and nothing is saved', async () => {
  const screen = setup(() => { throw new Error('No request expected'); });
  screen.signIn(null);
  assert.deepEqual(await screen.favourites.load(), []);
  assert.equal(screen.calls.length, 0);
});

test("another account never sees the previous account's favourites", async () => {
  const screen = setup(() => [boston]);
  await screen.favourites.load();
  screen.signIn({ id: 2 });
  assert.equal(screen.favourites.has(1), false);
  assert.deepEqual(screen.favourites.ids(), []);
});

test('a late answer for an account that signed out is ignored', async () => {
  let resolve;
  const screen = setup(() => new Promise(done => { resolve = done; }));
  const pending = screen.favourites.load();
  screen.signIn({ id: 2 });
  resolve([boston]);
  await pending;
  assert.deepEqual(screen.favourites.ids(), []);
});

test('clear forgets the favourites', async () => {
  const screen = setup(() => [boston]);
  await screen.favourites.load();
  screen.favourites.clear();
  assert.equal(screen.favourites.has(1), false);
});

function deferred() {
  let resolve, reject;
  const promise = new Promise((done, fail) => { resolve = done; reject = fail; });
  return { promise, resolve, reject };
}

test('an earlier favourites read cannot undo a successful save', async () => {
  const oldRead = deferred();
  const screen = setup((path, options) => options?.method === 'PUT' ? [boston] : oldRead.promise);
  const loading = screen.favourites.load();
  assert.equal(await screen.favourites.toggle(1), true);
  oldRead.resolve([]);
  assert.deepEqual(await loading, [1]);
  assert.equal(screen.favourites.has(1), true);
  // The next click must unsave, rather than repeat the successful PUT.
  await screen.favourites.toggle(1);
  assert.equal(screen.calls.at(-1).options.method, 'DELETE');
});

test('an earlier favourites read cannot restore a successfully removed favourite', async () => {
  const oldRead = deferred();
  let reads = 0;
  const screen = setup((path, options) => options?.method ? [] : ++reads === 1 ? [boston] : oldRead.promise);
  await screen.favourites.load();
  const loading = screen.favourites.load();
  assert.equal(await screen.favourites.toggle(1), false);
  oldRead.resolve([boston]);
  assert.deepEqual(await loading, []);
  assert.equal(screen.favourites.has(1), false);
});

test('a read started during a save cannot overwrite its completed result', async () => {
  const saving = deferred(), oldRead = deferred();
  const screen = setup((path, options) => options?.method ? saving.promise : oldRead.promise);
  const mutation = screen.favourites.toggle(1);
  const loading = screen.favourites.load();
  saving.resolve([boston]);
  assert.equal(await mutation, true);
  oldRead.resolve([]);
  assert.deepEqual(await loading, [1]);
});

test('a stale read failure does not trigger a caller to clear a newer save', async () => {
  const oldRead = deferred();
  const screen = setup((path, options) => options?.method ? [boston] : oldRead.promise);
  const loading = screen.favourites.load().catch(() => screen.favourites.clear());
  await screen.favourites.toggle(1);
  oldRead.reject(new Error('Earlier request failed'));
  await loading;
  assert.equal(screen.favourites.has(1), true);
});

test('clear invalidates pending reads even if the same account remains signed in', async () => {
  const oldRead = deferred();
  const screen = setup(() => oldRead.promise);
  const loading = screen.favourites.load();
  screen.favourites.clear();
  oldRead.resolve([boston]);
  assert.deepEqual(await loading, []);
  assert.deepEqual(screen.favourites.ids(), []);
});

test('a failed save still allows a fresh read to recover the current favourites', async () => {
  const screen = setup((path, options) => {
    if (options?.method) throw new Error('Save failed');
    return [boston];
  });
  await assert.rejects(screen.favourites.toggle(1), /Save failed/);
  assert.deepEqual(await screen.favourites.load(), [1]);
});
