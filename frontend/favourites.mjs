// Favourite restaurants of the signed-in account. The API keeps the list; this only remembers the ids
// for drawing the page, and forgets them as soon as another account (or nobody) is signed in.

export const FAVOURITES_FILTER = "Favourites";

// The three favourites calls, as request paths and options for the shared API client
export const favouriteCalls = Object.freeze({
  list: () => ["/customers/me/favourites", undefined],
  save: (restaurantId) => ["/customers/me/favourites/" + encodeURIComponent(restaurantId), { method: "PUT" }],
  remove: (restaurantId) => ["/customers/me/favourites/" + encodeURIComponent(restaurantId), { method: "DELETE" }],
});

export function createFavourites({ request, getUser }) {
  let owner = null; // the account the ids belong to
  let ids = [];
  const signedIn = () => getUser()?.id ?? null;
  const current = () => (owner !== null && owner === signedIn() ? ids : []);

  // Keep a response only if the same account is still signed in, so a late answer can't show another account's list
  function accept(account, restaurants) {
    if (account !== null && account === signedIn()) {
      owner = account;
      ids = restaurants.map((restaurant) => restaurant.id);
    }
    return current();
  }

  async function load() {
    const account = signedIn();
    if (account === null) { clear(); return []; }
    return accept(account, await request(...favouriteCalls.list()));
  }

  // Save or unsave; returns whether the restaurant is saved afterwards (as the API answered)
  async function toggle(restaurantId) {
    const account = signedIn();
    const call = has(restaurantId) ? favouriteCalls.remove(restaurantId) : favouriteCalls.save(restaurantId);
    accept(account, await request(...call));
    return has(restaurantId);
  }

  function has(restaurantId) { return current().includes(Number(restaurantId)); }
  function clear() { owner = null; ids = []; }

  return { load, toggle, has, clear, ids: () => [...current()] };
}
