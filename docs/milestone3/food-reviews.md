# Verified food ratings and reviews - Frank Williams

## Feature and customer flow

A customer can give a purchased food item an integer rating from 1 to 5 and an optional
plain-text comment (up to 1000 characters) after its order is delivered. The order detail page
shows **How was your food?** with a form for each unreviewed item. A successful submission shows
the saved review. Reopening the order restores that state from the API.

Menu cards show the item's average and number of verified reviews, or **No food reviews yet**.
**Read reviews** loads the newest 20 comments; **Show more reviews** loads another page. One
batch request loads all menu averages, so menu rendering does not issue one request per item.
Food review averages are separate from the restaurant's existing imported rating.

## How the implementation fits the system

```text
Delivered order form / menu cards (frontend/reviews.mjs)
                 |
Shared authenticated API client (frontend/api.mjs)
                 |
FastAPI review routes + account/role dependencies
                 |
ReviewService: ownership, delivered purchase, duplicate checks, averages
                 |
OrderRepository + MenuService (read) / ReviewRepository (write)
                 |
DATA_DIR/reviews.json: atomic replacement under shared transaction locks
```

| API | Permission and result |
| --- | --- |
| `GET /restaurants/{restaurant_id}/ratings` | Public. Active menu item IDs, count and average. |
| `GET /restaurants/{restaurant_id}/menu/{item_id}/reviews` | Public. `offset >= 0`, `limit=1..50` (default 20), newest first. Summary covers all reviews. |
| `GET /orders/{order_id}/reviews` | Active customer; only their own order. |
| `POST /orders/{order_id}/reviews` | Active customer; own delivered order and purchased item. Returns `201`. |

POST body: `{"menu_item_id": 1, "rating": 5, "comment": "Crisp crust"}`.
The account comes from the token, and the server supplies the review ID, order, restaurant and
UTC timestamp. Requests cannot choose another account or submit extra fields. Non-integer
ratings, including strings and booleans, are rejected with `422`.

Stored fields are `id`, `order_id`, `menu_item_id`, `customer_id`, `restaurant_id`, `rating`,
`comment` and `created_at`. Public review responses contain only `id`, `rating`, `comment` and
`created_at`; no account/order IDs, names, emails or delivery addresses. Free-text comments may
still disclose what a customer chooses to write, so the form asks users to omit personal data.

## Design decisions and trade-offs

- **Verified delivered purchases.** The backend, rather than button visibility, enforces ownership,
  delivered status and purchased item. Missing and non-owned orders both return `404`; invalid
  lifecycle or duplicate submissions return `409`. Managers and drivers cannot submit reviews.
- **One review per order/item.** Quantity does not multiply votes; repeat purchases may be rated
  again. The orders and review locks cover verification, duplicate detection and the atomic save,
  so simultaneous submissions cannot create two reviews for the same purchased item.
- **Separate review records.** Order snapshots, menu prices and imported restaurant ratings stay
  unchanged. Existing data volumes need no reset: a missing review file is read as empty, and the
  first successful review creates it. Corrupt existing files are not silently replaced.
- **Calculate averages on reads.** Sum of ratings / review count, rounded half-up to two decimals;
  an unrated item has `average_rating: null`. There is no cached counter that can drift after a
  failed write. JSON scans cost O(N) and suit this single-process demo, not a large production system.
- **Safe, recoverable UI.** Comments use DOM text nodes, not HTML. Request guards ignore responses
  from an old page/account. Failed requests show retry controls; duplicate POST responses reload
  saved reviews to reconcile a prior success whose response may have been lost.

In-process locks require one API worker. Multiple workers/hosts need a database transaction and
a unique `(order_id, menu_item_id)` constraint. Reviews currently have no editing, deletion,
moderation or abuse reporting. Offset pagination can shift while new reviews arrive; cursor
pagination would give a steadier large-scale browsing experience.

## Validation and demonstration

Local combined implementation: **1,197 Python tests and 82 Node frontend tests passed**.
The Python suite also passed in a fresh environment using FastAPI 0.165.1, Pydantic 2.14.4,
httpx2 2.18.0 and OpenTelemetry API 1.45.3. `requirements.txt` constrains OpenTelemetry API below
1.46 because that version's logger signature breaks the current FastAPI telemetry middleware.
The API test checks out a real cart, advances the manager/driver workflow to delivery, posts a
review, checks public privacy, rejects a duplicate and verifies persistence with a fresh client.
Service tests cover concurrency, atomic save failure, repeat purchases, old volumes, corruption,
pagination and averages. UI tests cover visibility, submitted values, saved/retry states, stale
responses and plain-text rendering. See `tests/test_review_service.py`, `tests/test_review_api.py`
and `tests/frontend/reviews.test.mjs`.

A headless Chrome check with isolated copied demo data passed customer sign-in, review submission,
saved state after reload, public average/comment display and a 390-pixel mobile layout without
horizontal overflow. Script-like comment text did not execute. The test browser was granted local
network access; external web fonts were blocked, so screenshots use the app's fallback font.
This is a builder-side check, not the independent clean-machine release acceptance required by #142.

For a source-based demo, use the README's API/frontend startup steps on the combined feature
branch. Sign in as the seeded Ben customer, open delivered **order #3**, review Pepperoni Pizza,
then open restaurant #1 and read its food reviews. The other item can still be reviewed, even
though it is currently unavailable. Use isolated copied data if you want to repeat a clean demo.

## Review and release status

Review in order: [#174](https://github.com/frankwilz/Food-delivery-app/pull/174) (core rules/storage),
[#176](https://github.com/frankwilz/Food-delivery-app/pull/176) (API), then
[#177](https://github.com/frankwilz/Food-delivery-app/pull/177) (interface). Dependent PRs target the
preceding branch for small diffs; retarget to main after the predecessor is merged. Two teammate
approvals are required before merging. AI-generated implementation/test assistance is recorded
in `docs/PROVENANCE.md`; independent teammate review is pending.

This feature is not included in the existing `m3-candidate-458c895` image archives. After these
changes are merged, build new images and repeat release verification before including the feature
in an assessed Docker release. Existing M3 contribution percentages remain unagreed.
