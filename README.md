# Food Delivery App

[![Tests](https://github.com/frankwilz/Food-delivery-app/actions/workflows/tests.yml/badge.svg)](https://github.com/frankwilz/Food-delivery-app/actions/workflows/tests.yml)

Food Delivery App is a team project. Milestone 3 adds order progression/cancellation, driver assignments and delivery tracking, role authorization, manager reports, verified food reviews, favourite restaurants, reorder and in-app notifications to the customer browsing/cart/checkout workflow. Requests follow route → service → repository → JSON, with Pydantic models and automated CI checks. The [M3 deployment and demo guide](docs/milestone3/README.md) explains the Docker package, demo accounts, all five scenarios and the pending independent release check. The [M2 summary](docs/milestones/M2.md) and [M2 decision receipt](docs/decision-receipt-m2.md) preserve the earlier integration evidence.

The current website has a **lime-green food-photo homepage**, restaurant search, illustrated restaurant/menu cards and customer ordering. Follow [Run the Frontend](#run-the-frontend) to prepare a fresh expanded demo catalog with **104 restaurants and 305 menu items**, including 300 fictional demo items for the imported restaurants.

**Team name:** Abdul & Friends

**M3 Project board:** https://github.com/users/frankwilz/projects/4

**Updated M3 candidate:** [download the current image package](https://github.com/frankwilz/Food-delivery-app/releases/tag/m3-candidate-20261204). Independent clean-machine acceptance is pending; this is not the final assessed release. Earlier boards: [M1](https://github.com/users/frankwilz/projects/2), [M2](https://github.com/users/frankwilz/projects/3).

## Requirements

For the Docker demo, use [Run with Docker Compose](#run-with-docker-compose-m3). Python is only needed for local development.

- Python 3.11 or newer
- `pip`
- Git

## Run with Docker Compose (M3)

Install and start Docker Desktop (or Docker Engine with Compose v2). Ports **5500** and **8000** must be free. The containers use the committed demo catalog, including the M3 order history; they do not download the optional Kaggle catalog.

From the repository root, load the two supplied image archives, then start the app:

```bash
docker load -i backend-m3.tar
docker load -i frontend-m3.tar
docker compose -f docs/milestone3/docker-compose.yml up -d
```

Compose uses the loaded `food-delivery-backend:m3` and `food-delivery-frontend:m3` images without building or pulling. These are Linux amd64 images; Docker Desktop can run them on Apple Silicon through emulation. Final assessed archive links and the release SHA will be recorded with the M3 release after independent deployment verification.

Open **http://localhost:5500** for the website, **http://127.0.0.1:8000/docs** for OpenAPI, or **http://127.0.0.1:8000/health** for the health check. Keep the frontend's API address at `http://127.0.0.1:8000`; the browser connects to the published host port. Demo accounts and passwords are listed under [Representative Data](#representative-data). For example, sign in as `ben.carter@example.com` with `Ben-demo-2026` to try customer ordering, or `dev.patel@example.com` with `Dev-demo-2026` for manager reports and the order queue.

The backend's named volume is initialized with image seed files on first start. It preserves accounts, carts, orders and deliveries across restarts and container replacement, without changing repository files. Compose sets `DATA_DIR` and a stable signing key, so no `.env` setup is needed and existing login tokens survive restarts until they expire. The included key is for this local demo; use a private signing key for a real deployment.

```bash
docker compose -f docs/milestone3/docker-compose.yml ps
docker compose -f docs/milestone3/docker-compose.yml logs
docker compose -f docs/milestone3/docker-compose.yml restart
docker compose -f docs/milestone3/docker-compose.yml down
```

`down` retains saved data. To deliberately reset the demo and erase its saved accounts/orders, use `down --volumes`, then start again. An existing volume keeps its data when images change; updated seeds only initialize a new volume.

Developers can build and export the same image names from the repository root:

```bash
docker build --platform linux/amd64 -f docs/milestone3/Dockerfile.backend -t food-delivery-backend:m3 .
docker build --platform linux/amd64 -f docs/milestone3/Dockerfile.frontend -t food-delivery-frontend:m3 .
docker save -o backend-m3.tar food-delivery-backend:m3
docker save -o frontend-m3.tar food-delivery-frontend:m3
```

Build both final submission images from the same assessed commit. Final release archives, member refactor evidence and the independent clean-machine check remain tracked in the M3 issues.

## Known limitations

- JSON locks protect threads in one backend process. Run one Uvicorn worker; multiple processes or backend replicas need shared storage locking or a database.
- Atomic replacement protects each JSON file separately. Updates spanning two files are not crash-atomic; checkout saves the order first and recovers the cart on retry. Delivery save errors roll the order back; interrupted moves block cancellation/reassignment until the original move is retried (see Delivery Lifecycle).
- Docker volumes retain existing data rather than merging new seed files. A deliberate volume reset erases saved state.
- Notifications are never pruned, and every new one rewrites `notifications.json`; each signed-in tab also polls the unread count every 20 seconds. That suits this demo; real use needs pruning of old notifications, or a database.
- The Compose deployment is a local demo with HTTP, demo accounts and a fixed demo signing key. Final image exports and independent deployment verification remain pending in the M3 issues.

## Setup

Clone the repository and enter the project directory:

```bash
git clone https://github.com/frankwilz/Food-delivery-app.git
cd Food-delivery-app
```

For an existing clone, update to the latest merged version on `main` before starting:

```bash
git fetch origin
git switch main
git pull --ff-only origin main
```

Open this same project folder in VS Code. A feature branch that already includes current `main` also works. The `m1-vertical-slice` tag stays at Milestone 1; running that checkout serves the earlier website.

Create and activate a virtual environment.

macOS or Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

Windows PowerShell:

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
```

Install the project dependencies:

```bash
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## Run the Application

For API-only development with the committed starter data, start the server from the repository root after activating the virtual environment:

```bash
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

The API is available at `http://127.0.0.1:8000`. The committed starter catalog has four restaurants and five menu items. For the expanded website, use the launch sequence below. Stop an existing API run with `Ctrl+C` before preparing/importing data or starting another server on port 8000.

## Run the Frontend

The frontend is a single page that calls the REST API with `fetch`. `index.js` handles browsing/navigation, `api.mjs` handles HTTP/session state, `account.mjs` renders account forms, and `shopping.mjs` renders ordering views and the manager order queue, `orders.mjs` holds the order status labels and the order-management API calls, and `roles.mjs` holds the role names and role checks. It has no build step or third-party JavaScript dependencies.

### Launch the updated website in VS Code

Use two terminals in the **same project folder**. Complete Setup first. The following macOS/Linux commands prepare a persistent demo catalog beside the repository and start the latest storefront.

**Terminal 1 — prepare the expanded catalog and run the API:**

```bash
source .venv/bin/activate
python -m pip install -r requirements.txt -r requirements-import.txt
catalog_dir="../food-delivery-demo-data"
if [ ! -d "$catalog_dir" ]; then
    mkdir -p "$catalog_dir"
    cp data/*.json "$catalog_dir/"
fi
python -m app.import_restaurants --data-dir "$catalog_dir" --demo-menus --dry-run
python -m app.import_restaurants --data-dir "$catalog_dir" --demo-menus
export DATA_DIR="$catalog_dir"
if [ ! -f "$catalog_dir/.secret-key" ]; then
    (
        umask 077
        python -c 'import secrets; print(secrets.token_hex(32))' > "$catalog_dir/.secret-key"
    )
fi
export SECRET_KEY="$(cat "$catalog_dir/.secret-key")"
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

The first run downloads the pinned Kaggle dataset and adds 100 restaurants with three sample menu items each. The sibling directory is initialized only if it does not exist, so rerunning these commands preserves its accounts, carts and orders. Repeated imports skip existing records/menus. The signing key is generated once in the sibling directory's private `.secret-key` file, outside Git. Keep this directory for future runs; reuse its `DATA_DIR` and signing key when restarting the API (see [Configuration](#configuration)).

**Terminal 2 — serve the frontend:**

Activate the virtual environment in this second terminal too (`source .venv/bin/activate` on macOS/Linux, or `.venv\Scripts\Activate.ps1` in PowerShell), then run:

```bash
python -m http.server 5500 --bind 127.0.0.1 --directory frontend
```

Open **[http://127.0.0.1:5500/#/](http://127.0.0.1:5500/#/)**. To view it inside VS Code, open the Command Palette, choose **Simple Browser: Show**, and enter that URL. With a fresh starter-data copy, you should see the lime homepage, food photos and **104 restaurants to explore**. Counts can differ if you preserve a catalog with custom restaurants or menus. Imported menus display a **Demo menu** notice; customers can register, add items, check out and view their saved orders.

Stop the frontend and API with `Ctrl+C` in their respective terminals. On later runs, set `DATA_DIR` to the existing demo directory before starting the API; running the API without it uses the four-restaurant starter catalog.

### Run with the starter catalog

The same lime frontend also works with the four committed restaurants, without Kaggle or Pandas:

1. Start the backend using [Run the Application](#run-the-application), on port `8000`.
2. Activate the virtual environment in a **second terminal**, then serve the frontend from the same repository root:

   ```bash
   python -m http.server 5500 --bind 127.0.0.1 --directory frontend
   ```

3. Open **[http://127.0.0.1:5500/#/](http://127.0.0.1:5500/#/)** in a browser.

The page must be served on port `5500`, either from `localhost` or `127.0.0.1`. The backend only accepts cross-origin requests from those two origins (`CORSMiddleware` in `app/main.py`). Opening `index.html` directly from the file system, or serving it on another port, fails with "Could not load restaurants". VS Code's Live Server extension also uses port 5500 by default. If the API runs somewhere else, change the **API address** field at the bottom of the page.

### If the website still looks outdated

- Check the branch/tag and project folder in VS Code. Use current `main` or a branch containing it, and run both servers from that same checkout.
- Stop an older frontend process already using port `5500`, then start the command above. An older clone can otherwise keep serving its own files.
- Open the HTTP URL above and hard-refresh the page (`Cmd+Shift+R` on macOS or `Ctrl+Shift+R` on Windows/Linux).
- If the lime UI shows only four restaurants, point the API's `DATA_DIR` at the expanded catalog and restart the API. Restaurant count depends on the selected data directory.

### Customer workflow in the browser

1. Click **Register**, enter your details and delivery address, and create an account. Registration signs you in automatically. Existing accounts use **Sign in**; the demo credentials are listed under [Representative Data](#representative-data).
2. Your name appears in the header. Click it to update your name, email or delivery address. The **Add restaurant** button appears only for a signed-in manager.
3. Open a restaurant, choose a quantity and click **Add to cart**. Unavailable menu items are marked. A mixed-restaurant API error is displayed beside the item without replacing your existing cart.
4. Open **Cart** to update quantities, remove items or clear the cart. Item prices, line totals, subtotal and total come from API responses.
5. Check the delivery address and click **Place order**. The confirmation shows the saved items, prices, total, address and status. **My orders** opens your order history and saved details.
6. Refresh to restore your session and retrieve the saved data. **Sign out** removes the token from this browser tab; changing the API address also signs you out. Expired or deactivated sessions show the API's error and require signing in again.
7. **Reports (managers only):** sign in as `dev.patel@example.com` and a **Reports** link appears in the header (`#/reports`). It shows the three [reports](#reports) as tables, each with its own empty state. Revenue is shown exactly as the API returns it (a 2-decimal string), and an API error is displayed on the page. The link is hidden for customers and drivers, and opening `#/reports` without the manager role shows a "managers only" message. The role is checked again on every sign-in, sign-out and session restore; the API also refuses reports to other roles (`403`).
8. **Order status and cancelling (6.5):** every order in **My orders** and on its detail page shows its status as a coloured pill. While an order is still `placed`, its detail page has a **Cancel order** button; it disappears once the restaurant starts preparing. If the API refuses (for example the order moved on in the meantime, `409`), its message is shown next to the button and the page reloads the order, so it shows the current status (and no button if it can no longer be cancelled).
9. **Order queue (managers only):** signed in as `dev.patel@example.com`, an **Order queue** link appears in the header (`#/order-queue`). It lists every customer's orders, newest first, with chips to filter by status (**All orders**, **Placed**, **Preparing** …). Each order offers only its next allowed kitchen step (**Mark preparing**, **Mark ready**) and **Cancel order** while it is `placed` or `preparing`; from `ready` on, the kitchen buttons are replaced by the delivery controls (step 10). After each action the queue reloads from the API; a `409` or `403` is shown above the list. Customers and drivers do not see the link, and opening `#/order-queue` shows a "managers only" message without calling the API.
10. **Delivery controls in the order queue (7.5, managers):** a `ready` order without an active delivery shows a driver picker and **Create delivery** (leave the picker on "Choose a driver" to create it `pending`). Once it has a delivery, the card shows its status and driver, with **Assign driver** / **Change driver** and **Cancel delivery** until the food is picked up. Delivery data (`GET /deliveries`, `GET /drivers`) is only loaded when the list has an order that is `ready` or later.
11. **My deliveries (7.5, drivers):** signed in as `eli.nguyen@example.com`, a **My deliveries** link appears in the header (`#/deliveries`). It lists the deliveries assigned to Eli, newest first, with the order, the restaurant to collect from and the delivery address, and one button for the next step: **Mark picked up**, then **Mark delivered**. Each step also moves the order (`out_for_delivery`, then `delivered`), and a refused step shows the API's message. Other roles see a "drivers only" message without calling the API.
12. **Delivery progress for customers (7.5):** once an order is `ready` or later, its detail page shows a **Delivery** section with the steps *Waiting for a driver → Driver assigned → Picked up → Delivered* and the current one highlighted (`GET /orders/{order_id}/delivery`). A `ready` order without a delivery yet says one will be arranged shortly.
13. **Notifications:** signed in, a bell appears in the header with a red badge counting unread notifications. As Ben, check out: the bell shows 1. As Dev, the bell shows the new order; move it to `preparing` and `ready` and assign Eli. As Eli, the bell shows the new delivery, and clicking it opens **My deliveries**. As Ben, the bell lists every step, newest first; clicking one opens that order and **Mark all read** clears the badge. Signing out removes the bell and stops polling.

13. **Favourites:** signed in, open a restaurant and click **♡ Save to favourites**; it turns into a dark **♥ Saved to favourites** (click again to remove). On the home page a **♥ Favourites** chip appears first in the cuisine row and shows only your saved restaurants, and saved restaurant cards carry a small **♥ Saved** tag. Each account has its own list; signed out, neither the chip nor the button is shown.
14. **Order again:** open one of your orders (**My orders** → an order) and click **Order again**. If every item can still be ordered, you go straight to the **Cart**, priced at today's prices. If some items are unavailable now, the page names them and offers **Go to cart**. A cart that already holds another restaurant's items shows the API's `409` message (clear the cart first). The button is only on your own orders.

**Full delivery demo in the browser (7.5):** as Dev, open **Order queue** → filter **Ready** → order #8 shows delivery #5 *Waiting for a driver*: pick **Eli Nguyen** and click **Assign driver**. Sign out, sign in as Eli, open **My deliveries** → **Mark picked up** → **Mark delivered**. Sign in as Ben (`ben.carter@example.com`): **My orders** shows order #8 as *Delivered*, and its page shows every delivery step done. As Dev again, **Reports** now counts the order in revenue.

Only the token is retained in `sessionStorage`, keyed by API address; profiles are fetched from `/customers/me`. Passwords are not persisted. The backend enforces ownership and roles on every protected request. Use a temporary `DATA_DIR` for browser demos as shown below.

### Showcase the vertical slice

To demo without changing the committed data, run the backend on a temporary copy of `data/`:

```bash
cp -r data /tmp/demo-data
DATA_DIR=/tmp/demo-data python -m uvicorn app.main:app --reload
```

Then walk through **Restaurant List → Search / Filter → Restaurant Details → Menu → Menu Items** in the browser:

| Step | In the frontend | API call |
| --- | --- | --- |
| Restaurant list | The home page shows every restaurant as a card | `GET /restaurants` |
| Search / filter | Type in the search box (name, cuisine or address), or click a cuisine chip | Filters the loaded list in the browser |
| Restaurant details | Click a card | `GET /restaurants/{id}` |
| Menu and menu items | The details page lists the menu, grouped by category, with prices | `GET /restaurants/{id}/menu` |
| Create a restaurant | Sign in as `dev.patel@example.com` using its demo password, click **Add restaurant**, fill in the form and click **Create restaurant**. Customers do not see the manager button; the backend also rejects unauthorized mutations. | `POST /restaurants` |
| Unknown restaurant | Go to `http://127.0.0.1:5500/#/restaurant/999` | `GET /restaurants/999` → 404, shown as "That restaurant doesn't exist" |
| Validation error | Create a restaurant with the same name and address as an existing one | `POST /restaurants` → 409, shown in the form |

After creating a restaurant, stop the backend (`Ctrl+C`) and start it again with the same `DATA_DIR`. The new restaurant is still there, because it was saved to `restaurants.json`. The API side of search and filter (`?search=`, `?cuisine=`, `?is_open=`, `?min_rating=`) can be shown in `/docs`.

### Import 100 more restaurants from Kaggle

The optional importer loads `doordash.csv` from [polartech's DoorDash Restaurant Data](https://www.kaggle.com/datasets/polartech/doordash-restaurant-data), using the [KaggleHub Pandas adapter](https://github.com/Kaggle/kagglehub#kaggledatasetadapterpandas). It selects the first **100 valid, unique restaurants** by default. Downloads happen only when you run the command; browsing the app does not require Kaggle, Pandas or network access.

Use the [updated website launch sequence](#launch-the-updated-website-in-vs-code) above to prepare/import the catalog and start both servers. Stop the backend before importing.

Keep this data directory to retain the imported catalog across restarts. Starting from the committed data produces **104 restaurants and 305 menu items**, including the four original restaurants and five original menu items. To enrich your existing working data instead, supply its directory with `--data-dir`. A downloaded file also works offline: `python -m app.import_restaurants --csv /path/to/doordash.csv --data-dir ../food-delivery-demo-data --demo-menus`. Increase `--limit` to expand the selection. Repeating the same import selects the same source identities instead of adding the next batch; existing restaurant IDs and details are retained. Invalid rows and duplicates are counted in the summary. Customers, carts and orders are untouched.

`--demo-menus` makes imported restaurants orderable with **three fictional, cuisine-based sample dishes and positive dollar prices per restaurant**. These dishes and prices are authored project demo content, not the restaurants' actual menus or offers and not supplied by Kaggle or DoorDash. Names start with **Demo** and descriptions with **Demo menu:** so the distinction stays visible in the app. The importer opens a newly seeded restaurant only after all three menu items are saved, using the normal menu and restaurant services.

The flag works both on a fresh import and on the same first 100 restaurants imported previously. It only targets the bounded source selection by name/address identity; it does not sweep all other custom restaurants. The four committed example identities and all existing menus, including inactive items, are left untouched. Restaurants with an existing menu are skipped entirely, so reruns do not duplicate dishes or reopen a restaurant you manually closed later. An existing empty restaurant that matches a selected source identity is included in this explicit opt-in. If a write fails partway through a new menu, the restaurant stays closed; inspect that partial menu manually rather than expecting a rerun to overwrite it. `--dry-run --demo-menus` previews restaurant additions, menu items and openings without writing any data files.

Column mapping: `loc_name` → name, `address` → address, the first nonempty food/category tag in `cuisines` → cuisine, and `review_rating` → rating (blank ratings become 0). Tags `Alcohol`, `Black Owned` and `Delivery` are skipped when choosing a cuisine. Rows tagged Convenience, Grocery, Florist, Personal Care, Pet Stores or Liquor Store are excluded so retail shops do not become restaurants. The app's existing schema validates lengths and ratings. Without `--demo-menus`, behavior is unchanged: imported restaurants start closed with no menu, because the source establishes neither live availability nor app menu items. A manager can add items through **Add menu item**, then use `PATCH /restaurants/{restaurant_id}` with `{"is_open": true}` in `/docs` to open it. With `--demo-menus`, opening a restaurant means it is enabled for this project's simulated ordering workflow, not that it is currently open on DoorDash.

Source record: dataset version **1**, published April 29, 2022, inspected November 20, 2026; Kaggle's metadata identifies BarkingData and lists the license as **Unknown**. External records are downloaded locally and are not committed to this repository. The inspected `doordash.csv` SHA-256 is `a38f71c1669425e898fa080c4934aefd57e6ef590711220f2aab145b3f348ff9`. The pinned version makes the selection reproducible; this historical catalog does not establish current DoorDash availability or delivery coverage.

## API Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Confirms that the API is running. |
| `GET` | `/restaurants` | Lists restaurants. Optional filters: `search`, `cuisine`, `is_open`, `min_rating` (422 for invalid values). |
| `GET` | `/restaurants/{restaurant_id}` | Returns one restaurant's details (404 if it does not exist). |
| `POST` | `/restaurants` | **Manager only.** Creates a restaurant; the server assigns the id (201; 401; 403 not a manager; 409 duplicate name + address; 422 invalid body). |
| `PATCH` | `/restaurants/{restaurant_id}` | **Manager only.** Partially updates a restaurant (200; 400 empty body; 401; 403; 404; 409 duplicate; 422). |
| `GET` | `/restaurants/{restaurant_id}/menu` | Returns a restaurant's menu items. Deactivated items are hidden unless `include_inactive=true` is sent (404 if the restaurant does not exist). |
| `GET` | `/restaurants/{restaurant_id}/menu/{item_id}` | Returns one menu item (404 if missing or owned by another restaurant). |
| `POST` | `/restaurants/{restaurant_id}/menu` | **Manager only.** Adds a menu item; the server assigns the id (201; 401; 403; 404; 409 duplicate name; 422 invalid body). |
| `PATCH` | `/restaurants/{restaurant_id}/menu/{item_id}` | **Manager only.** Partially updates a menu item, including `is_available` and `is_active` (200; 400 empty body; 401; 403; 404; 409 duplicate name; 422). |
| `DELETE` | `/restaurants/{restaurant_id}/menu/{item_id}` | **Manager only.** Deactivates a menu item (soft delete: sets `is_active` to `false` and keeps the record) and returns it (200; 401; 403; 404). |
| `POST` | `/customers` | Registers a customer account; the server assigns the id, sets `role` to `customer` and stores only a salted password hash (201; 409 duplicate email, case-insensitive; 422 invalid body). |
| `GET` | `/customers/me` | Returns the signed-in customer (200; 401 missing, invalid or expired token; 403 deactivated). Requires `Authorization: Bearer <token>`. |
| `PATCH` | `/customers/me` | Changes the signed-in customer's `name`, `email` and/or `delivery_address` (200; 400 empty body; 401; 403 deactivated; 409 duplicate email, case-insensitive; 422 invalid value, `null`, or a field that can't be changed here such as `id`, `role`, `is_active` or `password`). |
| `POST` | `/customers/me/deactivate` | Deactivates the signed-in customer's account and returns it with `is_active: false` (200; 401; 403 already deactivated). The record is kept, so the email stays taken. |
| `GET` | `/customers/me/favourites` | The signed-in account's favourite restaurants, most recently saved first, as they are now (200; 401; 403 deactivated). See [Favourites and Order Again](#favourites-and-order-again). |
| `PUT` | `/customers/me/favourites/{restaurant_id}` | Saves a restaurant as a favourite and returns the list; saving it again changes nothing; a closed restaurant can be saved (200; 401; 403; 404 no such restaurant; 422 invalid id). |
| `DELETE` | `/customers/me/favourites/{restaurant_id}` | Removes a favourite and returns the list; removing one that is not saved changes nothing (200; 401; 403; 422). |
| `POST` | `/auth/login` | Checks an email and password and returns a signed token (200; 401 wrong email or password; 403 deactivated account with the correct password; 422 invalid body). |
| `GET` | `/cart` | Returns or creates the signed-in customer's active cart, priced from the current menu. |
| `POST` | `/cart/items` | Adds a menu item and quantity to the signed-in customer's cart. |
| `PATCH` | `/cart/items/{menu_item_id}` | Changes a cart item's quantity. |
| `DELETE` | `/cart/items/{menu_item_id}` | Removes one cart item. |
| `DELETE` | `/cart` | Empties the active cart. |
| `POST` | `/checkout` | Saves an order with item/price/address snapshots, then closes the cart (201). |
| `GET` | `/orders` | Lists only the signed-in customer's orders, newest first. |
| `GET` | `/orders/all` | **Manager only.** Every order, newest first; `?status=placed` (or any status) filters (200; 401; 403; 422 unknown status). |
| `GET` | `/orders/{order_id}` | Returns an owned order; missing and other customers' orders both return 404. A manager can read any order. |
| `PATCH` | `/orders/{order_id}/status` | **Manager only.** Moves an order `placed` → `preparing` → `ready` (200; 401; 403 customer, driver or deactivated; 404 no such order; 409 move not allowed; 422 any other status). See [Order Lifecycle](#order-lifecycle). |
| `POST` | `/orders/{order_id}/cancel` | A customer cancels their own `placed` order; a manager cancels any `placed` or `preparing` order (200; 401; 403 driver or deactivated; 404 no such order, or another customer's; 409 too late to cancel). |
| `POST` | `/orders/{order_id}/reorder` | "Order again": adds one of your past orders' items to your cart at today's prices and returns `{cart, added, skipped}`; the past order is not changed (200; 400 a quantity would exceed 99; 401; 403; 404 not your order; 409 cart holds another restaurant's items, restaurant closed, or nothing can be ordered now). |
| `GET` | `/reports/revenue-by-restaurant` | **Manager only.** Revenue per restaurant from delivered orders, as 2-dp strings (200; 401; 403 customer, driver or deactivated). See [Reports](#reports). |
| `GET` | `/reports/top-items` | **Manager only.** Total quantity per menu item, cancelled orders excluded (200; 401; 403). |
| `GET` | `/reports/orders-by-status` | **Manager only.** Order count for every status, zeros included (200; 401; 403). |
| `GET` | `/notifications` | The signed-in account's notifications, newest first; `?unread=true` for unread only, `?limit=` 1–100 (default 50) (200; 401; 403 deactivated; 422). See [Notifications](#notifications). |
| `GET` | `/notifications/unread-count` | `{"unread": n}` for the signed-in account (200; 401; 403). |
| `PATCH` | `/notifications/{notification_id}/read` | Marks one of the caller's notifications read and returns it; repeating it is harmless (200; 401; 403; 404 missing or another account's). |
| `POST` | `/notifications/read-all` | Marks all the caller's unread notifications read: `{"marked_read": n}` (200; 401; 403). |
| `GET` | `/docs` | Opens FastAPI's interactive Swagger UI. |
| `GET` | `/openapi.json` | Returns the generated OpenAPI schema. |

Example health request:

```bash
curl http://127.0.0.1:8000/health
```

Expected response:

```json
{"status":"ok"}
```

Example restaurant requests:

```bash
curl http://127.0.0.1:8000/restaurants
curl "http://127.0.0.1:8000/restaurants?search=pizza&min_rating=4"
curl http://127.0.0.1:8000/restaurants/2
# Creating and updating need a manager's token (log in as dev.patel@example.com, see Authentication)
curl -X POST http://127.0.0.1:8000/restaurants \
  -H "Authorization: Bearer <manager token>" \
  -H "Content-Type: application/json" \
  -d '{"name": "Kelowna Curry House", "cuisine": "Indian", "address": "55 Pandosy Street", "rating": 4.4}'
curl -X PATCH http://127.0.0.1:8000/restaurants/2 \
  -H "Authorization: Bearer <manager token>" \
  -H "Content-Type: application/json" \
  -d '{"is_open": false}'
```

Restaurant endpoints return the `Restaurant` Pydantic model: `id`, `name`, `cuisine`, `address`, `rating` (0 to 5), and `is_open`.

### Search and filter

`GET /restaurants` accepts optional query parameters, which can be combined (all must match):

| Parameter | Meaning |
| --- | --- |
| `search` | Name **or** cuisine contains this text (case-insensitive), e.g. `?search=pizz`. |
| `cuisine` | Cuisine is exactly this value (case-insensitive), e.g. `?cuisine=Mexican`. |
| `is_open` | `true` or `false`. |
| `min_rating` | Rating is at least this value (0 to 5). |

No matches returns `200` with an empty list.

## Architecture

Restaurant requests follow the required layered path:

```text
GET/POST /restaurants, GET/PATCH /restaurants/{restaurant_id}
  -> FastAPI route in app/api/routes/restaurants.py
  -> RestaurantService in app/services/restaurant_service.py
  -> RestaurantRepository in app/repositories/restaurant_repository.py
  -> data/restaurants.json
```

Each layer has one responsibility:

- **Route:** Handles the HTTP endpoint, requests shared dependencies, and declares request/response models.
- **Service:** Holds the business rules: search/filter logic, 404 for unknown ids, no duplicate restaurant (same name **and** address, case-insensitive, so chains at different addresses are allowed), and no empty updates.
- **Repository:** The only code that reads or writes the JSON file: `get_all`, `get_by_id`, `create`, `update`. New ids are `max(existing ids) + 1` and the id is never overwritten, so ids stay stable and menu items keep pointing at the right restaurant. Each save writes a temporary file and swaps it in with `os.replace`, so a crash cannot leave a half-written file.
- **Persistence:** Stores restaurant data in `data/restaurants.json`.
- **Schema:** `app/schemas/restaurant.py` defines `Restaurant` (response), `RestaurantCreate` (POST body, no `id`) and `RestaurantUpdate` (PATCH body, every field optional, `null` rejected). Errors use the shared `ErrorResponse` model in `app/schemas/error.py`.

The route does not read the JSON file directly.

### Concurrent requests

FastAPI runs the routes in a thread pool, so two requests can change the same data file at once. Every change is a read → modify → write of the whole file, so without protection the second save would silently overwrite the first. That could lose a cart quantity, give two records the same id, create two accounts with one email, or turn a double-clicked **Place order** into two orders.

`app/repositories/json_repository.py` prevents this with one re-entrant lock per data file:

- **Repositories** hold their file's lock for the whole of each `create` and `update`.
- **Services** wrap each check followed by a write in `transaction(...)`, so the check is still true when the write happens. Examples are duplicate email/name checks, cart changes, and checkout. Checkout locks the carts and orders files together, so a cart becomes exactly one order.
- `transaction` takes its locks in a fixed order (sorted by file path), so two transactions over the same files cannot deadlock.

`tests/test_concurrency.py` starts several threads at the same moment and checks that nothing is lost or duplicated. These locks cover one server process, which is how the app runs. Several worker processes (`uvicorn --workers N`) would need file-system locks or a database.

### Customer-to-order integration (5.2)

`app/api/dependencies.py` builds every repository and service through FastAPI's `Depends` functions. Routes request services from that module. Checkout receives the customer and menu services, cart service/repository, restaurant repository and order repository; it never opens another subsystem's JSON file. Shared dependencies are reused within a request, and file paths come from `app.core.config` when repositories are built.

To demonstrate the complete API workflow in `/docs`, use a temporary copy of all six data files:

```bash
cp -r data /tmp/m2-demo-data
DATA_DIR=/tmp/m2-demo-data SECRET_KEY=local-demo-key python -m uvicorn app.main:app
```

Use a fresh temporary directory for each demo. The key above is only for the local demo; keep the same `DATA_DIR` and key when restarting.

| Step | In `/docs` | Expected result |
| --- | --- | --- |
| Register | `POST /customers` with `{"name":"Jordan Lee","email":"jordan.lee@example.com","password":"Jordan-demo-2026","delivery_address":"1200 Academy Way, Kelowna"}` | 201 and a customer id; no password in the response. |
| Sign in | `POST /auth/login` with the same email and password, then paste `access_token` into **Authorize** | Protected requests use this account. |
| Browse | `GET /restaurants?is_open=true`, then `GET /restaurants/1/menu` | Restaurant 1 and its current menu. |
| Add to cart | `POST /cart/items` with `{"menu_item_id":1,"quantity":2}` | The backend returns total 33.98. |
| Restart with the same command | Stop and restart the server, then `GET /customers/me` and `GET /cart` | The account and filled cart survive; the token still works. |
| Check out | `POST /checkout` | 201 with a saved order; keep its id. |
| View the order | `GET /orders` and `GET /orders/{order_id}` | The created order, including item, price and address snapshots. |
| Restart again | Restart with the same command, then repeat the order requests and `GET /cart` | The order survives; the active cart is new and empty. |

The full API demo uses the order-retrieval implementation from 4.6 (#48). The web frontend workflow is covered separately by 5.4 and 5.5.

## Menu Functionality

Menu requests follow the same layered path as restaurants:

```text
GET/POST/PATCH/DELETE /restaurants/{restaurant_id}/menu[/{item_id}]
  -> FastAPI routes in app/api/routes/menu.py
  -> MenuService in app/services/menu_service.py
  -> MenuItemRepository in app/repositories/menu_item_repository.py
  -> data/menu_items.json
```

- **Schemas** (`app/schemas/menu_item.py`): `MenuItem` (response), `MenuItemCreate` (POST body, no `id`/`restaurant_id`), `MenuItemUpdate` (PATCH body, every field optional). Errors use the shared `ErrorResponse` in `app/schemas/error.py`.
- **Fields:** `id`, `restaurant_id`, `name`, `description`, `price` (> 0), `category`, `is_available`, `is_active`.
- **Service rules:** the restaurant must exist; an item is only reachable through the restaurant that owns it; item names are unique within a restaurant (case-insensitive, 409); a PATCH with no fields is rejected (400).
- **Availability and deactivation:** an item has two separate flags.
  - `is_available: false` means temporarily out of stock. The item stays on the menu, marked as unavailable. Set it with `PATCH`.
  - `is_active: false` means removed from the menu. `DELETE` sets it (a soft delete, so the record and its id are kept for carts and orders that refer to it), and `PATCH` with `is_active: true` puts the item back. Deactivated items are hidden from the menu list unless `include_inactive=true` is sent, can still be fetched by id, and keep their name reserved. New items always start active.
- **One rule for ordering:** `MenuService.get_orderable_item(item_id)` returns the item only if it exists, is active and is available. Otherwise it raises a clear error: not found (404), or `MenuItemDeactivatedError` / `MenuItemUnavailableError` (both 409, both subclasses of `MenuItemNotOrderableError`). The cart and checkout call this method instead of checking the flags themselves.
- **Repository:** the only code that reads or writes `data/menu_items.json`. New ids are `max(existing ids) + 1`, and `id`/`restaurant_id` are never overwritten. Each save writes a temporary file and swaps it in with `os.replace`, so a crash cannot leave a half-written file.

Example: add a menu item (managers only).

```bash
curl -X POST http://127.0.0.1:8000/restaurants/1/menu \
  -H "Authorization: Bearer <manager token>" \
  -H "Content-Type: application/json" \
  -d '{"name": "Garlic Bread", "price": 5.99, "category": "Appetizers"}'
```

### Design decision: menu storage

Menu items are stored in their **own file** (`data/menu_items.json`) and linked to restaurants by `restaurant_id`, instead of being nested inside each restaurant in `restaurants.json`.

- **Why:** restaurant and menu code can be built and tested independently (separate repositories, no edits to the same file); updating one menu item does not rewrite every restaurant; item ids are unique across all restaurants, so an item can be addressed directly.
- **Trade-off:** JSON does not enforce the link, so the service checks that the restaurant exists before every menu operation, and `test_committed_menu_data_is_valid_and_consistent` checks that every `restaurant_id` in the data points to a real restaurant.

## Authentication

A customer logs in with their email and password and receives a token:

```bash
curl -X POST http://127.0.0.1:8000/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email": "ana.souza@example.com", "password": "Ana-demo-2026"}'
```

```json
{"access_token": "<token>", "token_type": "bearer"}
```

The token is sent on later requests in the `Authorization: Bearer <token>` header. In `/docs`, click **Authorize**, paste the token and every protected endpoint is then called with it. For example, to read the signed-in customer:

```bash
curl http://127.0.0.1:8000/customers/me -H "Authorization: Bearer <token>"
```

```text
POST /auth/login
  -> FastAPI route in app/api/routes/auth.py
  -> AuthService in app/services/auth_service.py
  -> CustomerRepository in app/repositories/customer_repository.py
  -> data/customers.json
```

- **Token:** a JWT signed with HS256 (`app/core/security.py`, using PyJWT). It holds only the customer id and an expiry time (60 minutes by default), never the email, role or password.
- **Signing key:** read from the `SECRET_KEY` environment variable and never hard-coded (see [Configuration](#configuration)).
- **Protecting an endpoint:** add `customer: dict = Depends(get_current_customer)` from `app/api/dependencies.py`. It reads the header, checks the token and loads the customer. It responds with `401` if the token is missing, invalid or expired, and `403` if the account has been deactivated.
- **Active customers:** whether an account is active is decided in one function, `ensure_active` in `app/services/customer_service.py`. `CustomerService.get_active_customer(customer_id)` uses it and also raises 404 for a missing account; the cart and checkout call it instead of checking `is_active` themselves. `AuthService` uses it at login and on every token check.
- **Updating an account:** `PATCH /customers/me` goes through `CustomerService.update_profile`. The body model, `CustomerUpdate`, only has `name`, `email` and `delivery_address` and forbids any other field, so `id`, `role`, `is_active` and the password hash can never be changed through it.
- **Deactivation:** `POST /customers/me/deactivate` sets `is_active` to `false` and keeps the record. After that, login returns `403`, but only when the password is correct, so a wrong password never reveals an account's status. Because the customer record is read on every request, tokens issued before deactivation stop working immediately with `403`, even though they have not expired.
- **Wrong email or wrong password:** both return the same `401` and message, so the response does not reveal which emails have accounts.

### Authorization (who may call what)

Which roles may call each route is in one place, the [Every route and who may call it](#every-route-and-who-may-call-it) table below, and `tests/test_authorization_audit.py` checks that table against the running app. In short: browsing, registration and login are public; restaurant and menu changes, the order queue and status changes, delivery management and the reports need a **manager**; a **driver** sees and moves only the deliveries assigned to it; everything else needs a signed-in, active account and acts on its own data. A missing or invalid token is `401`; a deactivated account or a role the route does not allow is `403`.

- **Where it is enforced:** in FastAPI dependencies in `app/api/dependencies.py`. `get_current_customer` checks the token and that the account is active. `require_roles(*roles)` builds on it and also checks that the account has one of the given roles, e.g. `require_roles(MANAGER, DRIVER)`; manager-only routes declare `dependencies=[Depends(require_manager)]`, where `require_manager = require_roles(MANAGER)`. A role `require_roles` does not know is a `ValueError` when the route is built, so a misspelt role stops the app from starting instead of refusing everyone. With one role the 403 reads `Only a manager can do this`; with several, `Only a manager or driver can do this`. Both run before the route body, so a refused request never reaches a service and writes nothing.
- **Own data only:** customer endpoints never take a customer id from the client. The id always comes from the token (`customer["id"]`), and services look up only that customer's records, so there is no way to name another customer's cart or account. Ids that are in the path (`/orders/{order_id}...`, `/deliveries/{delivery_id}...`) are checked against the account: another customer's order, or another driver's delivery, is `404`, the same as one that does not exist, so ids cannot be probed.
- **Demo:** log in as `dev.patel@example.com` (password in [Representative Data](#representative-data)) to get a manager token for the restaurant and menu forms in `/docs`.

### Every route and who may call it

Audit for 8.6 (#135). Every route the API serves is listed here, and `tests/test_authorization_audit.py` checks this table against the running app: it fails if a route is missing or listed but gone, and for every row it checks the real responses.

- **Anyone:** no token needed.
- **Any signed-in account:** an active account of any role (`customer`, `manager` or `driver`), acting on its own data.
- **A role name** (e.g. `Manager`, or `Manager or driver`): only active accounts with one of those roles.

A protected route answers `401` without a valid token, and `403` for a deactivated account or a role that is not listed, before the route runs, so nothing is written. When you add a route, add its row here; the audit test then covers its `401` and `403` cases. `/docs`, `/redoc` and `/openapi.json` are public and not part of the API, so they are not listed.

| Method | Path | Who may call it | Notes |
| --- | --- | --- | --- |
| `GET` | `/health` | Anyone |  |
| `GET` | `/restaurants` | Anyone |  |
| `POST` | `/restaurants` | Manager |  |
| `GET` | `/restaurants/{restaurant_id}` | Anyone |  |
| `PATCH` | `/restaurants/{restaurant_id}` | Manager |  |
| `GET` | `/restaurants/{restaurant_id}/menu` | Anyone | `include_inactive=true` also shows deactivated items. |
| `POST` | `/restaurants/{restaurant_id}/menu` | Manager |  |
| `GET` | `/restaurants/{restaurant_id}/menu/{item_id}` | Anyone |  |
| `PATCH` | `/restaurants/{restaurant_id}/menu/{item_id}` | Manager |  |
| `DELETE` | `/restaurants/{restaurant_id}/menu/{item_id}` | Manager |  |
| `POST` | `/customers` | Anyone | Always creates a `customer`. |
| `GET` | `/customers/me` | Any signed-in account | Own account only. |
| `PATCH` | `/customers/me` | Any signed-in account | Own account only; `role` cannot be changed. |
| `POST` | `/customers/me/deactivate` | Any signed-in account | Own account only. |
| `GET` | `/customers/me/favourites` | Any signed-in account | Own favourites only. |
| `PUT` | `/customers/me/favourites/{restaurant_id}` | Any signed-in account | Own favourites only. |
| `DELETE` | `/customers/me/favourites/{restaurant_id}` | Any signed-in account | Own favourites only. |
| `POST` | `/auth/login` | Anyone | A deactivated account gets `403` with the correct password. |
| `GET` | `/cart` | Any signed-in account | Own cart only. |
| `DELETE` | `/cart` | Any signed-in account | Own cart only. |
| `POST` | `/cart/items` | Any signed-in account | Own cart only. |
| `PATCH` | `/cart/items/{menu_item_id}` | Any signed-in account | Own cart only. |
| `DELETE` | `/cart/items/{menu_item_id}` | Any signed-in account | Own cart only. |
| `POST` | `/checkout` | Any signed-in account | Own cart only. |
| `GET` | `/orders` | Any signed-in account | Own orders only. |
| `GET` | `/orders/all` | Manager | Every customer's orders, optional `?status=` filter (6.4). |
| `GET` | `/orders/{order_id}` | Any signed-in account | Own orders only (another customer's order is `404`); a manager can read any order (6.4). |
| `PATCH` | `/orders/{order_id}/status` | Manager | Only `preparing` or `ready`, along the transition table (6.2). |
| `POST` | `/orders/{order_id}/cancel` | Customer or manager | A customer only their own order while `placed`; a manager while `placed` or `preparing`; drivers `403` (6.3). |
| `POST` | `/orders/{order_id}/reorder` | Any signed-in account | Own orders only, into the caller's own cart; another account's order is `404`, also for a manager. |
| `POST` | `/orders/{order_id}/delivery` | Manager | Only for a `ready` order with no active delivery (7.2). |
| `GET` | `/orders/{order_id}/delivery` | Any signed-in account | Own orders only; a manager any order. |
| `GET` | `/deliveries` | Manager | Every delivery, optional `?status=` filter. |
| `GET` | `/deliveries/mine` | Driver | Only the deliveries assigned to the driver. |
| `GET` | `/deliveries/{delivery_id}` | Any signed-in account | Manager any; driver only their own; customer only their orders' deliveries (otherwise `404`). |
| `PATCH` | `/deliveries/{delivery_id}/driver` | Manager | Only while `pending` or `assigned`; the account must be an active driver (7.2). |
| `PATCH` | `/deliveries/{delivery_id}/status` | Manager or driver | A driver only their own delivery (otherwise `404`); only a manager can cancel (7.3). |
| `GET` | `/drivers` | Manager | Active drivers, for assigning. |
| `GET` | `/reports/revenue-by-restaurant` | Manager | Reporting role (`REPORTING_ROLES`). |
| `GET` | `/reports/top-items` | Manager | Reporting role (`REPORTING_ROLES`). |
| `GET` | `/reports/orders-by-status` | Manager | Reporting role (`REPORTING_ROLES`). |
| `GET` | `/restaurants/{restaurant_id}/ratings` | Anyone | Food rating summaries for the active menu. |
| `GET` | `/restaurants/{restaurant_id}/menu/{item_id}/reviews` | Anyone | Paginated food reviews; no customer or order identifiers. |
| `GET` | `/orders/{order_id}/reviews` | Customer | Only the customer's own order (otherwise `404`). |
| `POST` | `/orders/{order_id}/reviews` | Customer | Own delivered order and purchased item only; duplicate `409`. |
| `GET` | `/notifications` | Any signed-in account | Own notifications only, newest first; `?unread=true`, `?limit=` (1–100, default 50). |
| `GET` | `/notifications/unread-count` | Any signed-in account | Own notifications only. |
| `PATCH` | `/notifications/{notification_id}/read` | Any signed-in account | Own notification only (another account's is `404`). |
| `POST` | `/notifications/read-all` | Any signed-in account | Own notifications only. |

### Roles

Every account has exactly one role, stored in `data/customers.json`. The role names are written once, as `CUSTOMER`, `MANAGER` and `DRIVER` in `app/schemas/customer.py` (mirrored for the browser in `frontend/roles.mjs`); all other code uses those names. `POST /customers` always creates a `customer`; managers and drivers exist only as seeded accounts, and no endpoint can change a role.

| Role | What it can do | Demo account |
| --- | --- | --- |
| `customer` | Browse restaurants and menus; manage its own profile and cart; check out; read its own orders and their deliveries, and cancel its own order while it is `placed`. | `ana.souza@example.com` |
| `manager` | Everything a signed-in account can do, plus: create and update restaurants and menu items; read every order (`GET /orders/all`), move orders to `preparing` and `ready`, and cancel them while `placed` or `preparing`; create deliveries, assign drivers, read every delivery and cancel a delivery; read the reports. | `dev.patel@example.com` |
| `driver` | Sign in and use the signed-in endpoints for its own account; list its deliveries (`GET /deliveries/mine`), read them, and mark them picked up and delivered (`PATCH /deliveries/{delivery_id}/status`). Another driver's delivery is `404`. Refused (`403`) on manager-only endpoints, when cancelling an order and when cancelling a delivery. | `eli.nguyen@example.com` |

**Decision (#123): reports are manager-only.** Reporting gets no separate role: the manager already runs restaurants and menus, and another role would add an account and more permission cases without anything in M3 needing it. The decision lives in one place, `REPORTING_ROLES = (MANAGER,)` in `app/api/dependencies.py`, so a reporting role can be added later by adding it there.

## Food ratings and reviews

Customers can review food after their own order is delivered. A rating is an integer from 1 to 5;
an optional comment is limited to 1000 characters. The server verifies the signed-in customer,
order ownership, delivered status and purchased item. There is one review per order/menu item,
regardless of quantity; a later purchase may receive another review. Duplicate submissions return
`409`, including concurrent requests. Reviews cannot currently be edited or deleted.

`GET /restaurants/{restaurant_id}/ratings` returns all active menu item summaries in one request.
`GET /restaurants/{restaurant_id}/menu/{item_id}/reviews?offset=0&limit=20` returns newest reviews
(maximum page size 50). The average always covers every review, rounded to two decimals, and is
`null` when there are no reviews. Public responses omit account IDs, names, emails, addresses and
order IDs; customers should avoid writing personal information in their comments. Food reviews
are separate from the restaurant's imported rating.

Reviews are saved atomically in `data/reviews.json` (or `DATA_DIR/reviews.json`). The file is optional
for older installations: public reads treat a missing file as empty without writing it, and the
first successful review creates it. No volume reset is needed. Back up this file with the other
data files. Corrupt existing files return a storage error rather than being overwritten.
Transactions protect purchase verification and duplicate checks in a single server process;
multiple workers or hosts require database transactions and a unique `(order_id, menu_item_id)`
constraint. Comments are plain text; moderation, review editing and abuse reporting are future work.

## Notifications

Signed-in accounts get in-app notifications about their orders and deliveries. They are created by the backend at
the moment a status change is saved, never by routes or the browser, and each account can only read and mark its own
(another account's notification is `404`).

| Event (service method) | Type | Who is notified | Message |
| --- | --- | --- | --- |
| Checkout (`CheckoutService.checkout`) | `order_placed` / `new_order` | The customer / every active manager | Your order #12 has been placed. / New order #12 is waiting in the order queue. |
| Manager moves the order (`OrderService.change_status`) | `order_preparing`, `order_ready` | The customer | The restaurant is preparing your order #12. / Your order #12 is ready and waiting for a driver. |
| Customer cancels (`OrderService.cancel`) | `order_cancelled` / `order_cancelled_by_customer` | The customer / every active manager | Your order #12 was cancelled. / Order #12 was cancelled by the customer. |
| Manager cancels (`OrderService.cancel`) | `order_cancelled` | The customer | Your order #12 was cancelled by the restaurant. |
| A driver is assigned (`DeliveryService.create_for_order` with a driver, `assign_driver`) | `driver_assigned` / `delivery_assigned` | The customer / the driver | Eli Nguyen will deliver your order #12. / New delivery #3 for order #12. |
| The driver is changed (`assign_driver`) | `delivery_reassigned` (plus the two above) | The previous driver | Delivery #3 for order #12 was reassigned to another driver. |
| Picked up / delivered (`DeliveryService.update_status`) | `order_out_for_delivery`, `order_delivered` | The customer | Your order #12 is on its way. / Your order #12 has been delivered. Enjoy! |
| Delivery cancelled (`DeliveryService.update_status`) | `delivery_cancelled` | Its driver, if it had one | Delivery #3 for order #12 was cancelled. |

The account that made a change is notified too (a customer gets "Order placed" as a confirmation). Managers are not
linked to restaurants, so every active manager hears about every order. A pending delivery without a driver, and
assigning the same driver again, notify no one.

**Design.** `app/services/notifier.py` holds every recipient and message rule. `OrderService`, `CheckoutService` and
`DeliveryService` receive a `Notifier` through their constructor (wired in `app/api/dependencies.py`) and call one
method per event; built without one, they get `NullNotifier`, which does nothing. Each call happens **after** the
service's `transaction(...)` block, so a refused or failed status change never reaches it. Writing the notification
inside the same transaction would not make the two files atomic together (see [Known limitations](#known-limitations)),
and it would turn a notification storage error into a `500` for a status change that was already saved. Instead the
notifier logs such an error and the request still succeeds: at worst a notification is lost, while the order and
delivery statuses stay the source of truth.

**Storage.** `data/notifications.json` (or `DATA_DIR/notifications.json`) is seeded empty. Each record has `id`,
`recipient_id`, `type`, `message`, `order_id`, `delivery_id` (delivery events only), `created_at` (UTC) and `is_read`.
All recipients of one event are saved in one write. A missing file reads as empty and is created by the first
notification, so Docker volumes from before this feature work without a reset. Notifications are never deleted.

**Frontend.** Signed-in accounts see a bell in the header (`frontend/notifications.mjs`). Its badge polls
`GET /notifications/unread-count` every 20 seconds, skips requests while the tab is hidden, backs off after errors and
stops on sign-out; it also refreshes after each page change. Only the newest count request's answer is shown, and a
request with no answer after 15 seconds is abandoned so polling carries on. Opening the bell lists the newest
notifications; clicking one opens the order (drivers: **My deliveries**) at once and marks it read meanwhile; **Mark all
read** clears the badge, and waits while the list is still loading so an older list cannot bring unread rows back.

## Business Rules

Cross-subsystem rules are enforced by backend services, request schemas and shared authentication dependencies, never only in the frontend. Each row names the code that enforces the rule and a test that proves it. `tests/test_business_rules.py` checks that every test named here exists.

| Rule | Where it is enforced | Proved by |
| --- | --- | --- |
| A deactivated customer can't create or modify a cart | `get_current_customer` in `app/api/dependencies.py`, and `CartService.get_or_create_active_cart` through `CustomerService.get_active_customer` | `tests/test_cart.py::test_deactivated_customer_gets_403_and_no_cart`, `tests/test_cart.py::test_deactivated_customer_cannot_add_items`, `tests/test_cart.py::test_service_get_cart_rejects_deactivated_customer` |
| At most one active cart per customer | `CartService.get_or_create_active_cart` checks and creates under the cart repository transaction lock, so concurrent first requests cannot create duplicate active carts | `tests/test_cart.py::test_repeated_get_cart_never_creates_a_second_active_cart`, `tests/test_concurrency.py::test_concurrent_first_cart_requests_create_one_active_cart` |
| Cart items come from only one restaurant | `CartService.add_item` (`DifferentRestaurantError`), and again at checkout in `CheckoutService.prepare` | `tests/test_cart.py::test_item_from_a_different_restaurant_returns_409_and_changes_nothing`, `tests/test_checkout.py::test_cart_mixing_restaurants_cannot_be_checked_out` |
| Unavailable, deactivated or nonexistent items can't be added | `CartService.add_item` through `MenuService.get_orderable_item` | `tests/test_cart.py::test_unavailable_item_returns_409`, `tests/test_cart.py::test_deactivated_item_returns_409`, `tests/test_cart.py::test_unknown_item_returns_404` |
| Quantities are valid | `CartItemAdd` and `CartItemUpdate` in `app/schemas/cart.py` (whole number, 1 to 99), `CartService.add_item` (combined total), `CheckoutService.prepare` (stored quantities) | `tests/test_cart.py::test_add_invalid_quantity_returns_422`, `tests/test_cart.py::test_update_invalid_quantity_returns_422_and_changes_nothing`, `tests/test_cart.py::test_add_beyond_the_maximum_combined_quantity_returns_400`, `tests/test_checkout.py::test_invalid_stored_quantity_returns_400` |
| The backend calculates totals | `price_lines` in `app/services/pricing.py`, used by `CartService.priced` and `CheckoutService.calculate_totals`; the cart stores only ids and quantities | `tests/test_cart.py::test_totals_for_several_items_and_quantities`, `tests/test_cart.py::test_prices_are_never_stored_in_the_cart`, `tests/test_checkout.py::test_any_price_or_total_sent_by_the_client_is_ignored`, `tests/test_checkout.py::test_checkout_uses_the_shared_pricing_function` |
| Checkout revalidates menu availability and prices | `CheckoutService.revalidate_items` through `MenuService.get_orderable_item`, then `calculate_totals` with the current menu items | `tests/test_checkout.py::test_item_made_unavailable_after_adding_returns_409_naming_it`, `tests/test_checkout.py::test_item_deactivated_after_adding_returns_409_naming_it`, `tests/test_checkout.py::test_price_changed_between_adding_and_checkout_uses_the_new_price` |
| Checkout requires a valid customer | `get_current_customer`, and `CheckoutService.prepare` through `CustomerService.get_active_customer` | `tests/test_checkout.py::test_checkout_requires_sign_in`, `tests/test_checkout.py::test_deactivated_customer_gets_403` |
| Orders are only created from a valid cart | `CheckoutService.prepare`: the customer's own active, non-empty cart, an existing and open restaurant, valid quantities and orderable items; nothing is written if a check fails | `tests/test_checkout.py::test_empty_cart_returns_400`, `tests/test_checkout.py::test_missing_restaurant_returns_404`, `tests/test_checkout.py::test_closed_restaurant_returns_409`, `tests/test_checkout.py::test_another_customers_cart_is_not_used`, `tests/test_checkout.py::test_failed_checkout_does_not_create_an_order` |
| The cart is not cleared until the order is saved | `CheckoutService.checkout` holds cart/order transaction locks and calls `OrderRepository.create` first and `CartService.mark_checked_out` after; each order records its `cart_id`, so a cart becomes at most one order | `tests/test_checkout.py::test_cart_is_closed_only_after_the_order_is_saved`, `tests/test_checkout.py::test_order_save_failure_leaves_the_cart_unchanged`, `tests/test_checkout.py::test_checking_out_twice_creates_only_one_order`, `tests/test_checkout.py::test_order_saved_but_cart_not_closed_is_not_ordered_twice` |
| Relationships stay valid after restarts | Repositories assign stable ids (`max + 1`) and save atomically; API removals keep referenced records, and orders keep snapshots of names, prices and the address | `tests/test_integration.py::test_customer_cart_and_order_persist_after_server_restarts`, `tests/test_workflow.py::test_representative_data_has_valid_relationships_and_totals`, `tests/test_orders.py::test_menu_price_change_after_checkout_does_not_change_the_order` |
| Orders only move along the allowed transitions, and only the right account can make each move | `ORDER_TRANSITIONS` and `check_transition` in `app/services/order_service.py`, used by `OrderService.change_status` (manager) and `OrderService.cancel` (customer while `placed`, manager while `placed` or `preparing`) | `tests/test_order_statuses.py::test_every_other_move_is_refused_with_409`, `tests/test_order_lifecycle.py::test_invalid_transition_returns_409_and_leaves_the_file_unchanged`, `tests/test_order_lifecycle.py::test_customer_cannot_cancel_once_the_order_is_past_placed`, `tests/test_order_lifecycle.py::test_manager_cannot_cancel_a_ready_or_later_order` |
| A status change never rewrites the order's history | `OrderRepository.update_status` writes only `status` and `updated_at`; items, prices, totals and the address stay as saved at checkout | `tests/test_order_lifecycle.py::test_status_change_leaves_the_snapshot_byte_for_byte_unchanged`, `tests/test_order_lifecycle.py::test_delivered_and_cancelled_orders_keep_their_history` |
| A delivery is only created for a `ready` order, and an order has at most one active delivery | `DeliveryService.create_for_order` checks and creates under the deliveries and orders locks; a cancelled delivery can be followed by a new one | `tests/test_delivery_service.py::test_order_must_be_ready`, `tests/test_delivery_service.py::test_second_active_delivery_for_the_same_order_is_rejected`, `tests/test_delivery_service.py::test_two_managers_creating_at_once_make_one_delivery` |
| A delivery and its order never disagree after a successful status change | `DeliveryService.update_status` checks both transition tables, then saves the order and the delivery under one `transaction`; a failed second save is finished by a retry (see [Delivery Lifecycle](#delivery-lifecycle)) | `tests/test_delivery_progress.py::test_the_whole_delivery_from_ready_to_delivered_stays_in_step`, `tests/test_delivery_progress.py::test_an_order_that_cannot_move_stops_the_delivery_too`, `tests/test_delivery_progress.py::test_delivery_save_failure_rolls_back_the_order_and_retry_succeeds` |
| Notifications are only created for status changes that succeed | `Notifier` (`app/services/notifier.py`) is called by `CheckoutService`, `OrderService` and `DeliveryService` only after their `transaction(...)` has saved the change; a refused or failed change never reaches it, and a notification storage error is logged without failing the change | `tests/test_notification_events.py::test_refused_order_changes_create_no_notification`, `tests/test_notification_events.py::test_refused_delivery_changes_create_no_notification`, `tests/test_notification_events.py::test_delivery_save_error_rolls_back_and_notifies_no_one`, `tests/test_notification_events.py::test_notification_storage_error_does_not_fail_the_status_change` |
| Favourites only hold restaurants that exist, and each account sees only its own | `FavouriteService.add` checks the restaurant (`404`) and saves under the customers lock; the routes only use the signed-in account's id | `tests/test_favourites.py::test_an_unknown_restaurant_is_404_and_nothing_is_written`, `tests/test_favourites.py::test_each_account_only_sees_its_own_favourites`, `tests/test_favourites.py::test_saves_at_the_same_time_are_all_kept` |
| Order again never changes the past order and follows the cart's rules | `ReorderService.reorder` only reads the order, checks each item with `MenuService.get_orderable_item` and adds them with `CartService.add_lines` (all or nothing, one restaurant, quantity limit); the cart is priced from the current menu | `tests/test_reorder.py::test_the_past_order_is_never_changed`, `tests/test_reorder.py::test_the_cart_uses_todays_prices_not_the_old_ones`, `tests/test_reorder.py::test_items_that_can_no_longer_be_ordered_are_skipped_with_a_reason`, `tests/test_reorder.py::test_a_cart_with_another_restaurants_items_is_409_and_unchanged` |
| Only an active driver can be assigned to a delivery | `DeliveryService.get_driver`, used by `create_for_order` and `assign_driver`: the account must exist (`404`), have the `driver` role and be active (`409`) | `tests/test_delivery_service.py::test_a_non_driver_cannot_be_assigned`, `tests/test_delivery_service.py::test_a_deactivated_driver_cannot_be_assigned`, `tests/test_delivery_service.py::test_an_unknown_driver_is_404` |

**Gap found and fixed (5.3):** the one-restaurant rule was only checked when an item was added. If `carts.json` was changed outside the API, checkout would accept a cart that mixed restaurants and save an order with another restaurant's item. `CheckoutService.prepare` now rechecks every item's restaurant with the same `DifferentRestaurantError` and refuses with `409`.

## Favourites and Order Again

Two conveniences for customers, built on the existing cart and order rules.

**Favourites** (`GET`/`PUT`/`DELETE /customers/me/favourites`): an account saves restaurants it likes and sees them on the home page.

- **Storage:** the restaurant ids are kept on the account's own record in `customers.json`, as `favourite_restaurant_ids` (newest first). Accounts saved before this existed have no such field, which means no favourites, so no data file or Docker volume needs to change. `GET /customers/me` does not return the field.
- **Always current:** only ids are stored, so a favourite shows the restaurant as it is now (renamed, closed or reopened).
- **Safe to repeat:** `PUT` and `DELETE` are idempotent; saving twice or removing one that is not saved changes nothing. Saving checks and writes under the customers lock, so two saves at once are both kept.

**Order again** (`POST /orders/{order_id}/reorder`): puts the items of one of your past orders back in your cart.

- **The past order is never changed.** Only the cart is written.
- **Today's menu, not the old snapshot:** the cart is priced from the current menu like any cart, and checkout checks everything again. Items that are now unavailable or removed are left out and listed in `skipped` with the reason, instead of refusing the whole reorder.
- **The cart's own rules apply** through `CartService.add_lines`, all or nothing: a cart holding another restaurant's items is refused (`409`, clear it first); quantities are added to items already in the cart (`400` above 99). A closed restaurant (`409`, the same rule as checkout) or an order with nothing orderable (`409`) adds nothing.
- **Only your own orders:** another account's order is `404`, as for reads, also for a manager, because the items go into the caller's own cart.

## Order Lifecycle

Every order starts as `placed` at checkout and then moves through these statuses. The names are defined once, in `app/schemas/order.py` (`ORDER_STATUSES`), and the allowed moves are one table, `ORDER_TRANSITIONS` in `app/services/order_service.py`.

```
placed → preparing → ready → out_for_delivery → delivered
   ↘          ↘
    cancelled   cancelled
```

| From | Allowed next | Notes |
| --- | --- | --- |
| `placed` | `preparing`, `cancelled` | New orders start here. |
| `preparing` | `ready`, `cancelled` | The last status an order can be cancelled from. |
| `ready` | `out_for_delivery` | Can no longer be cancelled. |
| `out_for_delivery` | `delivered` | |
| `delivered` | none (final) | Counts toward revenue in the reports. |
| `cancelled` | none (final) | Kept in `orders.json` and still retrievable. |

- **One place decides:** every status change must call `check_transition(current, new)`, which raises `InvalidStatusTransitionError` (`409`) for any move not in the table, including staying in the same status or leaving a final status. `allowed_next_statuses(status)` lists the moves the frontend may offer.
- **Who may make each move** is checked by the endpoint that makes it, not by the table:

| Move | Who | Endpoint |
| --- | --- | --- |
| `placed` → `preparing` → `ready` | Manager | `PATCH /orders/{order_id}/status` with `{"status": "preparing"}` or `{"status": "ready"}` |
| `placed` → `cancelled` | The customer who placed it, or a manager | `POST /orders/{order_id}/cancel` |
| `preparing` → `cancelled` | Manager only | `POST /orders/{order_id}/cancel` |
| `ready` → `out_for_delivery` → `delivered` | The delivery's driver, or a manager | Set by the delivery workflow when the delivery is picked up and completed; see [Delivery Lifecycle](#delivery-lifecycle) |

- **Manager status changes (6.2):** `OrderService.change_status` checks and saves under the orders lock, so two managers cannot both move the same order. A move the table does not allow returns `409` and leaves `orders.json` unchanged; a status other than `preparing` or `ready` in the body is a `422`, because cancelling and the delivery statuses have their own workflows.
- **Cancelling (6.3):** `OrderService.cancel` lets a customer cancel only their own order and only while it is `placed` (once the kitchen has started, `409` tells them to contact the restaurant); another customer's order is `404`, the same as for reads. A manager can cancel what the table allows. From `ready` on, nobody can cancel (`409`). Drivers get `403`. A cancelled order stays in `orders.json` and is still returned by `GET /orders` and `GET /orders/{order_id}`.
- **Manager reads (6.4):** `GET /orders/all` lists every customer's orders newest first, with an optional `status` filter for the order queue (`OrderService.list_all`). A manager can also read any single order with `GET /orders/{order_id}` (`OrderService.get_for_account`); customers and drivers still only see their own, and `GET /orders` is still the caller's own list for everyone.
- **Only the status changes.** Items, prices, totals and the delivery address are checkout snapshots and are never rewritten by a status change. `OrderRepository.update_status` writes only `status` and `updated_at` (when the status last changed; `null` for an order still as placed).
- **Existing data:** orders saved in M2 have status `placed`, which is still valid, so `orders.json` loads unchanged.

## Delivery Lifecycle

Once an order is `ready`, a manager creates its delivery and assigns a driver; the driver then picks the food up and delivers it. Deliveries are stored in `data/deliveries.json` (`DeliveryRepository`), the statuses are defined once in `app/schemas/delivery.py` (`DELIVERY_STATUSES`), and the allowed moves are one table, `DELIVERY_TRANSITIONS` in `app/services/delivery_service.py`.

```
pending → assigned → picked_up → delivered
   ↘         ↘
    cancelled  cancelled
```

| From | Allowed next | What happens to the order |
| --- | --- | --- |
| `pending` | `assigned`, `cancelled` | Stays `ready`. A new delivery has no driver yet. |
| `assigned` | `picked_up`, `cancelled` | Stays `ready`. The driver can still be changed. |
| `picked_up` | `delivered` | Moves to `out_for_delivery`. The driver can no longer change. |
| `delivered` | none (final) | Moves to `delivered`, so it counts toward revenue. |
| `cancelled` | none (final) | Stays `ready`, so a new delivery can be created. |

- **Creating (7.2):** `DeliveryService.create_for_order` only accepts an order that is `ready` (`409` otherwise, `404` for no such order). An order has at most one **active** delivery (`pending`, `assigned` or `picked_up`): a second one is `409`, while a cancelled delivery can be followed by a new one. Passing a driver creates the delivery as `assigned`, otherwise it is `pending`. The check and the save hold the deliveries and orders locks, so two managers cannot both create one.
- **Assigning a driver (7.2):** `DeliveryService.assign_driver` sets the driver of a `pending` delivery (it becomes `assigned`) or changes the driver of an `assigned` one. The account must exist (`404`), have the `driver` role and be active (`409` for a customer, a manager or a deactivated driver). Once picked up, the driver cannot change (`409`).
- **Progress and completion (7.3):** `DeliveryService.update_status` moves a delivery along the table. The assigned driver or a manager marks it `picked_up` and then `delivered` (`complete`); only a manager can cancel. Both moves need a driver on the delivery. Every move is checked against **both** tables (`check_delivery_transition` and the orders' `check_transition`) before anything is written, so a refused move (`409`) changes neither file.
- **Who sees what:** a manager can read any delivery, a driver only those assigned to them, and a customer only the deliveries of their own orders. Anything else is `404`, as for orders, so ids of other people's deliveries are not revealed.

**Endpoints (7.4)**, in `app/api/routes/deliveries.py`. Roles are checked by the route's dependency before anything is read, so a refused request writes nothing; every error uses the shared `{"detail": "..."}` format.

| Method | Path | Who | Responses |
| --- | --- | --- | --- |
| `POST` | `/orders/{order_id}/delivery` | Manager | `201` the delivery; body optional, `{"driver_id": 5}` assigns straight away. `404` no such order or driver; `409` order not `ready`, already has an active delivery, or not an active driver. |
| `GET` | `/orders/{order_id}/delivery` | Any signed-in account | `200` the order's current delivery (active, or else the latest). `404` not your order, or no delivery yet. |
| `GET` | `/deliveries` | Manager | `200` every delivery, newest first; `?status=pending` etc. to filter. |
| `GET` | `/deliveries/mine` | Driver | `200` the driver's own deliveries, newest first, each with the order's `restaurant_id` and `delivery_address` (a driver cannot read the order itself). |
| `GET` | `/deliveries/{delivery_id}` | Any signed-in account | `200`, or `404` if the account may not see it. |
| `PATCH` | `/deliveries/{delivery_id}/driver` | Manager | Body `{"driver_id": 5}`. `200` now `assigned`. `404` no such delivery or driver; `409` past `assigned`, or not an active driver. |
| `PATCH` | `/deliveries/{delivery_id}/status` | Assigned driver or manager | Body `{"status": "picked_up"}`, `"delivered"` or `"cancelled"` (manager only). `200`; `403` a driver cancelling; `404` another driver's delivery; `409` a move either table refuses; `422` any other status. |
| `GET` | `/drivers` | Manager | `200` the active drivers (`id`, `name`), for choosing whom to assign. |

Demo with the committed data: order 8 is `ready` and its delivery 5 is `pending`. As Dev (manager) assign Eli with `PATCH /deliveries/5/driver` `{"driver_id": 5}`; as Eli (driver) send `PATCH /deliveries/5/status` with `{"status": "picked_up"}` and then `{"status": "delivered"}`; `GET /orders/8` now shows `delivered`, and the revenue report includes it.

### Keeping the order in step: write order and recovery (7.3)

Picking up and completing change two files, `orders.json` and `deliveries.json`. `update_status` holds both locks (`transaction(deliveries, orders)`) for the whole call, validates everything first, then writes **the order first and the delivery second**, with the same timestamp on both.

- **If the order save fails,** nothing has been written: both files are unchanged and the call can simply be repeated.
- **If the delivery save fails after the order was saved,** the original orders are restored under both locks and the API returns a storage error. Retrying performs the original move normally. Snapshots and timestamps are restored too.
- **If the process crashes between saves, or rollback also fails,** the order may remain one step ahead. Only the original pickup/completion can finish that interrupted move: it skips the already-saved order and saves the delivery with the order's timestamp. Cancellation and driver reassignment return `409` until recovery succeeds, so they cannot strand the order. After recovery the normal lifecycle rules apply.
- **Why this order:** keeping the delivery at its previous status makes the interrupted move recognizable and retryable. JSON replacement is atomic per file, not across both files; this recovery protocol does not claim crash-atomic storage.
- Covered by the isolated save-failure, rollback-failure, cancellation/reassignment and retry tests in `tests/test_delivery_progress.py`.


## Reports

`ReportService` in `app/services/report_service.py` calculates three read-only reports from the order snapshots in `data/orders.json`. It only reads files, never writes them. Because the figures come from the names, quantities and totals saved at checkout, an item renamed, repriced or deactivated later still reports as it was ordered.

| Report | What counts | Sorted by |
| --- | --- | --- |
| Revenue by restaurant | The sum of `total` over **`delivered`** orders only. Cancelled and in-progress orders never count. Calculated with `Decimal` and rounded half-up to 2 decimals. Restaurants without a delivered order are left out. | Revenue, largest first, then `restaurant_id` ascending |
| Top items | The total `quantity` per `menu_item_id` over every order **except `cancelled`** ones. An order still in progress counts, because it is real demand. The item is shown with the name from its newest snapshot. | Quantity, largest first, then `menu_item_id` ascending |
| Orders by status | The number of orders in each status. **Every status is listed, including those with 0 orders.** | Count, largest first, then status name ascending |

- **Endpoints:** `GET /reports/revenue-by-restaurant`, `GET /reports/top-items` and `GET /reports/orders-by-status` (`app/api/routes/reports.py`, response models in `app/schemas/report.py`). The whole router is protected by `require_reporting`, so a request without a token gets `401`, and a customer, driver or deactivated account gets `403`, before any order data is read. `revenue` is sent as a string with exactly 2 decimals (e.g. `"35.97"`), so no rounding happens in JSON; display it as given.
- **Statuses:** `ORDER_STATUSES` in `app/schemas/order.py` is the one list of statuses: `placed`, `preparing`, `ready`, `out_for_delivery`, `delivered`, `cancelled`. The moves between them are in [Order Lifecycle](#order-lifecycle).
- **Empty data:** with no orders, revenue and top items are empty lists and every status has a count of 0. That is not an error.

## Error Handling

Every error response is JSON with the shared `ErrorResponse` shape, `{"detail": "..."}`, and every error status is listed in `/docs`.

| Status | When |
| --- | --- |
| `400` | An empty profile/restaurant/menu update; a combined cart quantity above the limit; checkout without a filled active cart or with an invalid stored quantity. |
| `401` | The login email or password is wrong, or a protected endpoint was called with a missing, invalid or expired token. The response includes a `WWW-Authenticate: Bearer` header. |
| `403` | The account has been deactivated (at login with the correct password, and on every protected endpoint, including with a token issued before deactivation), or the account does not have the role an endpoint requires (e.g. a customer or driver called a manager-only endpoint). |
| `404` | Missing restaurant/menu item, item not owned by the requested restaurant, item not in the cart, or missing/non-owned order. |
| `409` | Duplicate restaurant/menu item/email; mixed-restaurant cart addition or checkout; unavailable/deactivated item; checkout with a closed restaurant, an unorderable item or a cart already saved as an order. |
| `422` | Invalid input: a wrong type, a value out of range, a missing required field, an unknown or server-assigned field (`id`, `restaurant_id`), `null` in a `PATCH`, or malformed JSON. For `422` responses, `detail` is FastAPI's list of validation errors. |
| `500` | A data file is missing, unreadable or corrupt. The client receives `{"detail": "Data storage error"}`, and the full error is written to the server log. |

## Configuration

The default data directory is `data/` at the repository root. Set the `DATA_DIR` environment variable to use a different directory without changing application code:

```bash
DATA_DIR=/absolute/path/to/test-data python -m uvicorn app.main:app --reload
```

The configured directory must contain all six files: `restaurants.json`, `menu_items.json`, `customers.json`, `carts.json`, `orders.json` and `deliveries.json`. `notifications.json` (seeded empty) and `reviews.json` are optional: a missing one reads as empty and is created by its first write. This setting allows automated tests to use isolated temporary data instead of modifying the committed representative data.

Login tokens are configured with two more environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `SECRET_KEY` | A random key generated at startup | Signs login tokens. Without it, every token stops working when the server restarts (including each `--reload`), so set it to keep users signed in. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | How long a login token stays valid. |

```bash
SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')" python -m uvicorn app.main:app --reload
```

## Representative Data

Representative restaurant data is stored in:

```text
data/restaurants.json
```

The committed file contains four restaurant records with stable integer identifiers (two Pizza, one Mexican, one Japanese; one closed), so search and filters can be demonstrated.

`data/customers.json` contains five accounts, at least one per role: two active customers, one deactivated customer, one manager and one driver. Passwords are stored only as salted PBKDF2-SHA256 hashes (`app/core/security.py`). The demo passwords are:

| Email | Password | Role | Active |
| --- | --- | --- | --- |
| `ana.souza@example.com` | `Ana-demo-2026` | customer | yes |
| `ben.carter@example.com` | `Ben-demo-2026` | customer | yes |
| `chloe.martin@example.com` | `Chloe-demo-2026` | customer | no |
| `dev.patel@example.com` | `Dev-demo-2026` | manager | yes |
| `eli.nguyen@example.com` | `Eli-demo-2026` | driver | yes |

`data/carts.json` and `data/orders.json` complete the linked demo data. Every order has its own checked-out cart, and there is an order in every status:

| Order | Customer | Restaurant | Status | Total | Delivery | Shows |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Ben | Boston Pizza | `placed` | 35.97 | — | An M2 order, saved before statuses existed; the manager can move it to `preparing` |
| 2 | Chloe | Taco Bell | `placed` | 6.49 | — | Kept after the account was deactivated |
| 3 | Ben | Boston Pizza | `delivered` | 45.97 | 1, `delivered` by Eli | Revenue; Pepperoni at its old price of 15.99 (the snapshot, not today's 16.99) |
| 4 | Chloe | Taco Bell | `delivered` | 24.05 | 2, `delivered` by Eli | Revenue from a now-deactivated customer |
| 5 | Ben | Taco Bell | `delivered` | 12.98 | 3, `delivered` by Eli | Revenue |
| 6 | Ben | Boston Pizza | `cancelled` | 27.98 | — | Cancelled while `placed`; left out of revenue and top items |
| 7 | Ben | Boston Pizza | `out_for_delivery` | 26.48 | 4, `picked_up` by Eli | Eli can mark it delivered |
| 8 | Ben | Taco Bell | `ready` | 6.87 | 5, `pending`, no driver yet | The manager can assign a driver |
| 9 | Ben | Boston Pizza | `preparing` | 13.99 | — | The manager can mark it ready, or cancel it |

With this data the manager's reports are not empty: revenue is 45.97 (Boston Pizza) and 37.03 (Taco Bell), Crunchwrap Supreme is the most-ordered item, and every status has at least one order. Ben also has an active restaurant-2 cart totaling 15.27, so logging in as Ben allows an immediate checkout demo. Ana has no carts or orders, so she can demonstrate a fresh workflow.

`data/deliveries.json` holds the five deliveries in the table. Each one is in step with its order (`pending` ↔ `ready`, `picked_up` ↔ `out_for_delivery`, `delivered` ↔ `delivered`), every order that has left the kitchen has one, and every order that has changed status has an `updated_at` after its `created_at`. `tests/test_workflow.py` checks all of this, and `tests/data_consistency.py` checks the links between all six files. Every customer, restaurant, menu-item and cart reference points to an existing record; order totals reflect saved snapshots rather than current menu prices.

## Tests

Run the test suite from the repository root:

```bash
python -m pytest -q
```

For just the five M3 scenarios (9.5), run `python -m pytest -q tests/test_m3_scenarios.py`. These authenticated API scenarios use the six temporary JSON stores from `tests/conftest.py`, with no service mocks or direct writes to order/delivery state. The existing Python 3.11/3.13 GitHub Actions jobs discover and run all five as part of the full suite.

| M3 scenario | What is checked |
| --- | --- |
| Standard fulfillment | Customer cart/checkout → manager kitchen progression and driver assignment → driver pickup/completion → customer progress and all three manager reports. Revenue starts only after delivery. |
| Item unavailable before checkout | Checkout returns `409`, all six stores remain unchanged, no partial order/delivery exists, and checkout succeeds after availability is restored. |
| Menu price change | Checkout uses the current price; later menu changes cannot rewrite the saved order. |
| Address change | A new checkout uses the current address, including changes after adding to the cart; the previous order retains its original address. |
| Cancellation and invalid transitions | Eligible customer/manager cancellations succeed; skipping steps, cancelling too late, duplicate cancellation and moving completed deliveries are refused without data changes. Cancelled orders never count as delivered revenue. |

Run the frontend HTTP/session and ordering tests with Node.js 22 or newer (Node is only needed for these tests, not to serve the frontend):

```bash
node --test tests/frontend/*.test.mjs
```

| File | Covers |
| --- | --- |
| `tests/test_health.py` | `GET /health`. |
| `tests/test_restaurants.py` | Restaurant endpoints, search and filters, validation, the repository and service, and committed data integrity. |
| `tests/test_menu.py` | Menu endpoints, validation, duplicate names, availability, deactivation (soft delete), `get_orderable_item`, the repository, and committed data integrity. |
| `tests/test_customers.py` | Customer registration, duplicate emails (case-insensitive), validation, password hashing, the repository and service, and committed data integrity. |
| `tests/test_auth.py` | Login (valid, wrong password, unknown email, invalid body), tokens (expired, tampered, forged, malformed), `get_current_customer` (missing, invalid and expired tokens), and the `SECRET_KEY` setting. |
| `tests/test_customer_update.py`, `tests/test_deactivation.py` | Profile changes, immutable/invalid fields, deactivation and invalidation of existing sessions. |
| `tests/test_roles.py` | Role-constants refactor (9.8): role names defined once and mirrored in `frontend/roles.mjs`, no role string written anywhere else in `app/` or `frontend/`, and `require_roles` rejecting unknown roles. |
| `tests/test_authorization.py` | Customer/manager/driver permissions, `require_roles` with one or several roles, 401/403 contracts, and ownership isolation. |
| `tests/test_authorization_audit.py` | Authorization audit (8.6): the README route table lists every API route exactly once, and for every row the real responses match it: `401` without a token or with an invalid one, `403` for roles not listed and for a deactivated account of every role that is listed (no data file changes), allowed roles let through, public routes need no token, and `401`/`403` documented in OpenAPI. Every role in `ROLES` must have an active demo account, so a new role is audited on every route. |
| `tests/test_cart.py` | Active-cart lifecycle, one-restaurant and availability rules, quantities, pricing and persistence. |
| `tests/test_checkout.py`, `tests/test_orders.py` | Checkout validation, current prices, save-before-close/recovery, immutable snapshots and private order reads. |
| `tests/test_order_lifecycle.py` | Order lifecycle endpoints. 6.2: allowed manager moves, `409` for every invalid move with `orders.json` unchanged, `422` for statuses not set there, the snapshot byte-for-byte unchanged, `403` for customers, drivers and deactivated accounts, `401`, `404`, and the OpenAPI entry. 6.3: customer cancels own `placed` order, manager cancels `placed`/`preparing`, `409` from `ready` on (customer: from `preparing` on), `404` for another customer's order, `403` driver/deactivated, the cancelled order still retrievable with its snapshot. 6.4: `GET /orders/all` newest first and filtered by status, `403`/`401` for everyone but managers, a manager reads any single order, customer routes still return only the caller's orders, and reads change nothing. 6.6: every allowed move and cancel through the API after a real checkout, representative invalid moves rejected with `orders.json` unchanged, and historical integrity: after a menu price/name change, a menu-item deactivation, a restaurant rename/close and a customer address change, delivered and cancelled orders still show their original items, prices, totals and address (customer and manager views). |
| `tests/test_favourites.py` | Favourites: empty at first, newest first, saved on the account and kept after a restart, saving twice and removing an unsaved one change nothing, a closed restaurant can be saved, unknown restaurant `404` with nothing written, the restaurant shown as it is now, each account sees only its own (managers and drivers too), not part of `GET /customers/me`, kept after a profile update, `401`/`403`, `422` ids, concurrent saves all kept, OpenAPI. |
| `tests/test_reorder.py` | Order again: same items and quantities in the cart, the past order unchanged, today's prices, unavailable or removed items skipped with a reason, nothing orderable `409`, closed restaurant `409`, another restaurant's cart `409` unchanged, quantities added to existing lines and `400` above the limit with nothing added, a cancelled order can be reordered, reorder then checkout makes a new order, another account's order `404` (also for a manager), `401`/`403`, OpenAPI. |
| `tests/test_order_statuses.py` | Order statuses and the transition table (6.1): the table covers exactly `ORDER_STATUSES`, every allowed move passes, every other move (same status, backwards, skipping a step, leaving a final status) is refused with `409`, unknown statuses are rejected, saved `placed` orders still load, every status is accepted by the `Order` model, and no status string is written anywhere else in `app/`. |
| `tests/test_reports.py` | Report calculations (8.2/8.5): delivered-only revenue as exact 2-dp `Decimal`, cancelled orders left out of top items, snapshot names, every status counted with zeros, the tie rule, empty data, and that no data file changes. Report endpoints (8.3): 401 without a token, 403 for customers, drivers and deactivated accounts, 200 for the manager with data and with empty data, and the OpenAPI response shapes. |
| `tests/test_business_rules.py` | Business-rule documentation points to existing service methods and tests; the full rule table is supplied by the 5.3 fix. |
| `tests/test_notification_service.py`, `tests/test_notifier.py` | Notification storage (missing file reads as empty, one save per event, concurrent writes and mark-read keep every change), newest-first lists, unread counts, own-only mark-read (`404` otherwise), and each event's recipients and messages, including active managers only and a logged (not raised) storage error. |
| `tests/test_notifications_api.py`, `tests/test_notification_events.py` | The four notification endpoints (ownership, filters, limits, `401`/`403`/`404`/`422`, missing file, OpenAPI), and every event through the real API: checkout, kitchen moves, customer/manager cancels, driver assignment and reassignment, pickup, delivery and cancellation; refused or failed changes create no notification, and a notification write error does not fail the change. |
| `tests/test_concurrency.py` | Concurrent JSON changes, unique IDs, active-cart creation and one order per cart within one server process. |
| `tests/test_demo_scenarios.py`, `tests/test_regressions.py` | Full subsystem/demo scenarios and reproductions of the checkout/cart race fixed in PR #95; restored through the 5.8 PR. |
| `tests/test_m3_scenarios.py` | The five authenticated M3 workflows (9.5): fulfillment through delivery/reports, unavailable checkout with no partial writes, current pricing, address snapshots, eligible cancellation and invalid transitions. All six JSON stores are isolated; saved relationships and read-only reports are checked. |
| `tests/test_workflow.py` | Five-file data consistency, the seeded checkout demo, and a new customer's registration → login → browsing → cart → checkout → order retrieval. |
| `tests/test_integration.py` | Restaurant/menu integration, error handling, API documentation, and real `uvicorn` restart tests, including a registered customer, filled cart and saved order across two restarts with the same `DATA_DIR`. |
| `tests/frontend/api.test.mjs` | Registration/sign-in, bearer headers, API errors, session restore/isolation, stale responses and profile updates. Report calls (8.4): the three `/reports` paths with the bearer token, money kept as the API's string, empty lists, a role `403` that keeps the session, a `401` that signs out, and a report discarded after sign-out. |
| `tests/frontend/notifications.test.mjs` | Notification calls, badge text, links per role, the unread-count poller (interval, sign-out, stale account, out-of-order answers, timeout, backoff and recovery, hidden tab) and the bell (list, plain-text messages, open at once while marking read, mark all read and its ordering with list loads, retry, account change). |
| `tests/frontend/shopping.test.mjs` | Cart edits/removal/clear, invalid quantity, checkout retry, saved-order rendering, stale responses and API-supplied totals. 6.5: status pills in order history and detail; the Cancel button only while `placed`, posting to `/orders/{id}/cancel` and rendering the returned order; a refused cancel shows the API message and reloads the order, dropping the button once it moved on; the order queue is managers-only with no request otherwise, offers only the allowed moves per status, sends `PATCH /orders/{id}/status` or the cancel call and reloads, filters by status, and shows a `409`. Order again: only on your own orders, posts to `/orders/{id}/reorder` and opens the cart when everything was added, names the items left out with a **Go to cart** link, and shows a refused reorder's message. |
| `tests/frontend/roles.test.mjs` | 9.8: the role names match the API's, `hasRole` with several roles and when signed out, `isManager`, and `canViewReports` for each role. |
| `tests/frontend/favourites.test.mjs` | Favourites: the three `/customers/me/favourites` calls, load in the API's order, save/remove toggling as the API answers, nothing requested when signed out, another account never sees the previous account's favourites, a late answer after switching accounts is ignored, and clear. |
| `tests/frontend/orders.test.mjs` | Order again: the reorder call, offered only on the caller's own orders, and the summary (item count, items left out). 6.5: status labels in lifecycle order, the next manager step for each status, which roles and statuses get a Cancel button, `canManageOrders` per role, and the paths, methods and bodies of the three order-management calls. |

**Isolated test data:** `tests/conftest.py` copies all six JSON files into a fresh temporary folder before **every** test and sets their paths in `app.core.config`. Feature tests start with empty carts, orders and deliveries; the seeded workflow test explicitly restores the representative history in its temporary directory. Tests can create and update freely without changing the committed data or affecting each other. Restart tests use separate copies through `DATA_DIR`.

**Continuous integration:** `.github/workflows/tests.yml` runs the Python suite on 3.11/3.13 and frontend tests on Node 22 for every push and PR. Python jobs also check that `data/` was not modified. This round requests Abdul138, EuReKaA99 and tayo-ak; each PR needs at least two teammate approvals and green checks before merging.

## Repository Structure

```text
Food-delivery-app/
├── .github/workflows/tests.yml     # CI: runs pytest on every push and PR
├── app/
│   ├── api/
│   │   ├── dependencies.py         # shared repository/service construction and auth
│   │   └── routes/
│   │       ├── auth.py
│   │       ├── cart.py
│   │       ├── checkout.py
│   │       ├── customers.py
│   │       ├── menu.py
│   │       ├── notifications.py
│   │       ├── orders.py
│   │       └── restaurants.py
│   ├── core/
│   │   ├── config.py               # DATA_DIR, data file paths, token settings
│   │   ├── errors.py               # shared domain errors (401, 404, 409, ...)
│   │   └── security.py             # salted password hashing, login tokens
│   ├── repositories/
│   │   ├── cart_repository.py
│   │   ├── customer_repository.py
│   │   ├── json_repository.py      # JsonRepository base: load, atomic save, next_id
│   │   ├── menu_item_repository.py
│   │   ├── notification_repository.py
│   │   ├── order_repository.py
│   │   └── restaurant_repository.py
│   ├── schemas/
│   │   ├── auth.py
│   │   ├── cart.py
│   │   ├── customer.py
│   │   ├── error.py
│   │   ├── health.py
│   │   ├── menu_item.py
│   │   ├── notification.py
│   │   ├── order.py
│   │   └── restaurant.py
│   ├── services/
│   │   ├── auth_service.py
│   │   ├── cart_service.py
│   │   ├── checkout_service.py
│   │   ├── customer_service.py
│   │   ├── favourite_service.py    # favourite restaurants, stored on the account
│   │   ├── menu_service.py
│   │   ├── notification_service.py
│   │   ├── notifier.py               # which event notifies whom, and the message
│   │   ├── order_service.py
│   │   ├── pricing.py
│   │   ├── reorder_service.py      # "order again": a past order's items back into the cart
│   │   └── restaurant_service.py
│   └── main.py                     # app, /health, error handlers, CORS
├── data/
│   ├── carts.json
│   ├── customers.json
│   ├── deliveries.json
│   ├── menu_items.json
│   ├── notifications.json          # seeded empty
│   ├── orders.json
│   └── restaurants.json
├── docs/
│   ├── PROVENANCE.md
│   ├── decision-receipt-m2.md
│   └── milestones/M2.md
├── frontend/
│   ├── index.html                  # page markup
│   ├── index.js                    # navigation, restaurant browsing and manager form
│   ├── api.mjs                     # HTTP, token/session state and backend errors
│   ├── account.mjs                 # registration, sign-in and account forms
│   ├── shopping.mjs                # menu/cart actions, checkout, order views and the order queue
│   ├── orders.mjs                  # order status labels, which buttons to offer, order calls (incl. reorder)
│   ├── favourites.mjs              # favourites calls and the signed-in account's saved restaurant ids
│   ├── notifications.mjs           # header bell, unread badge and polling
│   ├── roles.mjs                   # role names (mirroring app/schemas/customer.py) and role checks
│   ├── shopping.css
│   └── styles.css                  # page styles
├── scrum/
│   ├── sprint-planning-m1.md
│   ├── sprint-planning-m2.md
│   └── team-agreement.md
├── tests/
│   ├── conftest.py                 # isolated temporary data for every test
│   ├── test_auth.py
│   ├── test_authorization.py
│   ├── test_cart.py
│   ├── test_checkout.py
│   ├── test_customer_update.py
│   ├── test_customers.py
│   ├── test_deactivation.py
│   ├── test_favourites.py
│   ├── test_health.py
│   ├── test_integration.py
│   ├── test_menu.py
│   ├── test_orders.py
│   ├── test_reorder.py
│   ├── test_restaurants.py
│   ├── test_workflow.py
│   └── frontend/                   # Node built-in tests; no npm install required
├── README.md
└── requirements.txt
```

## Milestone 1 Submission Check

1. `python -m pytest -q` passes locally, and the GitHub Actions check is green on `main`.
2. The backend and frontend start with the documented commands, and the vertical slice works in the browser.
3. `/docs` lists every endpoint with a description, parameters, request and response models, and error responses.
4. `docs/PROVENANCE.md` and the scrum notes in `scrum/` are complete.
5. Every feature has a GitHub Issue with acceptance criteria and labels, and is on the Project board.
6. All work is merged into `main` through reviewed pull requests.
7. Create and push the `m1-vertical-slice` tag on the final commit.
8. Record the repository, Project board and tag URLs, the full commit SHA and the agreed contribution percentages in the submission PDF.
