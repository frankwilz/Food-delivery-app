# M3 deployment and demo guide

This folder is the deployment bundle for the integrated order lifecycle, delivery and reporting system. Running the supplied images needs Docker Engine with Compose v2 (or Docker Desktop); Python, Node, Git and the source repository are not needed on the demo machine.

Final image download URLs, the assessed SHA and `m3-release` tag are pending #142/#145. Contribution percentages are not agreed yet. The commands below describe the required package; they do not claim that the final archives or independent check have been completed.

## Package and startup

Keep the two archives beside this folder:

```text
m3-package/
  backend-m3.tar
  frontend-m3.tar
  milestone3/
    docker-compose.yml
    README.md
    Dockerfile.backend
    Dockerfile.frontend
    nginx.conf
    openapi.json
    demo-data.json
    refactors.md
```

Start Docker and free host ports 5500 and 8000. From inside `milestone3/`, run:

```bash
docker load -i ../backend-m3.tar
docker load -i ../frontend-m3.tar
docker compose up -d --wait
docker compose ps
```

Both containers should become healthy. Compose uses the loaded images `food-delivery-backend:m3` and `food-delivery-frontend:m3`, with no build, pull, `.env` file or repository mount. Images use Linux amd64; Docker Desktop can emulate them on Apple Silicon.

| Service | Address |
| --- | --- |
| Website | http://localhost:5500 |
| API / health | http://127.0.0.1:8000/health |
| Interactive API | http://127.0.0.1:8000/docs |
| Live OpenAPI JSON | http://127.0.0.1:8000/openapi.json |

Keep the website's API address at `http://127.0.0.1:8000`. The browser calls that published host port. Both `localhost:5500` and `127.0.0.1:5500` are accepted frontend origins.

`openapi.json` is a checked snapshot of the app's API contract. `demo-data.json` is a reference bundle of all six seed datasets baked into the backend image, with their source commit. It predates notifications: images built after the notifications feature also seed an empty `notifications.json`, so regenerate this bundle with the next release. Editing that reference file does not change running containers. The packaged demo uses the committed four-restaurant catalog; the optional 100-restaurant Kaggle import is not needed or downloaded during deployment.

## Sign in and roles

| Account | Password | Role / demo use |
| --- | --- | --- |
| ana.souza@example.com | Ana-demo-2026 | Customer; starts without orders or a cart. |
| ben.carter@example.com | Ben-demo-2026 | Customer; historical orders and an active cart totaling 15.27. |
| dev.patel@example.com | Dev-demo-2026 | Manager; restaurants/menus, order queue, delivery assignment/cancellation and reports. |
| eli.nguyen@example.com | Eli-demo-2026 | Driver; My deliveries, pickup and completion of assigned deliveries. |
| chloe.martin@example.com | Chloe-demo-2026 | Deactivated customer; login must return 403. |

Every active account can manage its own profile/cart, check out and read its own orders. Customers cancel their own `placed` orders; managers can cancel `placed` or `preparing` orders. Driver access to another driver's delivery is 404. Only managers edit menus, assign deliveries or read reports. Drivers mark their own deliveries picked up/delivered. Missing/invalid tokens return 401; deactivated or disallowed roles return 403.

For API checks, call `POST /auth/login` in `/docs` with a demo email/password, copy `access_token`, select **Authorize**, and paste the token. Authorize again when changing roles. All route inputs, status codes and response models are available there.

## Five demo scenarios

Use separate browser sessions for customer, manager and driver, or sign out when switching roles. Keep the order/delivery IDs returned by the API or displayed in the UI.

1. **Standard fulfillment:** sign in as Ben and check out his active cart. As manager, find the new order in Order queue and mark it `preparing`, then `ready`; create its delivery and assign Eli. As Eli, open My deliveries and mark it picked up, then delivered. Ben's order detail should show matching progress. Manager reports should include the delivered order's total and item quantities; it must not count as revenue before delivery. The seeded delivered revenue starts at 45.97 for Boston Pizza and 37.03 for Taco Bell.
2. **Unavailable before checkout:** as Ana, add an available item to the cart. As manager, mark that item unavailable. Ana's checkout must return 409 and preserve the cart, with no partial order/delivery. Restore availability and retry; checkout should succeed.
3. **Current prices:** add two Pepperoni Pizzas to a customer's cart, then change their menu price to 18.50 as manager. Checkout must charge 37.00. Restore the menu price afterward; the saved order must keep its 18.50 unit price and 37.00 total.
4. **Address snapshots:** save an order with the customer's original address. Add another cart, change the customer's address in Account, then check out. The new order must use the new address while the old order keeps the original one.
5. **Cancel and invalid moves:** cancel a customer's new `placed` order; it stays retrievable as cancelled. A customer cannot cancel after `preparing`, while a manager can cancel then. In `/docs`, trying to move a `placed` order directly to `ready`, create a delivery for a non-ready order, or mark an assigned delivery delivered before pickup must return 409 and leave data unchanged. Completed deliveries cannot move backward. Cancelled/in-progress orders do not contribute delivered revenue.

The automated equivalents are the five tests in `tests/test_m3_scenarios.py`, run by CI on Python 3.11 and 3.13. They use isolated data and include snapshot, relationship, report and rejected-write checks.

## Persistence, stop and troubleshooting

```bash
docker compose restart
docker compose down
docker compose up -d --wait
docker compose logs --tail=100
```

The named volume keeps all data files across restart and container replacement; a new volume is initialized from the backend image. Notifications are kept in the same volume (`notifications.json`): a volume created before that feature has no such file, which the backend reads as no notifications and creates on the first one, so no reset is needed. Compose sets `DATA_DIR` and a stable local-demo signing key. Login tokens survive restarts until expiry (60 minutes). `down` keeps saved data. Only use `docker compose down --volumes` when deliberately erasing this demo's saved accounts, carts and orders; the next startup then restores the image seeds.

If images are missing, load both archives and check `docker image ls`; Compose intentionally does not pull them. If a port is busy, stop the existing local server/container using it. If the UI cannot reach the API, check `/health`, the API address and `docker compose ps/logs`. An existing volume retains its records when images change, so changed seeds do not overwrite saved data.

## Independent release checklist (#142)

Zay (or another teammate who did not build the images) must run this on a machine/VM that has never held the repository. Record actual results and evidence in #142; all boxes below remain pending until that happens.

- [ ] Record both archive URLs/checksums, image IDs and the exact common build SHA.
- [ ] Copy only the two archives and this folder to the clean machine; no source checkout.
- [ ] Follow the startup commands without installing Python/Node or rebuilding/pulling images.
- [ ] Confirm both containers healthy, the website, `/health`, `/docs` and `/openapi.json`.
- [ ] Sign in as customer, manager and driver; confirm role-specific views and deactivated-account rejection.
- [ ] Complete all five scenarios above and record their order/delivery IDs and outcomes.
- [ ] Verify a saved order and a still-valid login token after restart and after `down`/`up` without deleting volumes.
- [ ] Confirm no setup steps beyond Docker, both archives and this folder were needed; record tester, date and machine/VM.

## Build/export and known limits

The builder runs these from the repository root at the agreed final commit, after all required PRs merge:

```bash
docker build --platform linux/amd64 --label org.opencontainers.image.revision=COMMIT_SHA -f docs/milestone3/Dockerfile.backend -t food-delivery-backend:m3 .
docker build --platform linux/amd64 --label org.opencontainers.image.revision=COMMIT_SHA -f docs/milestone3/Dockerfile.frontend -t food-delivery-frontend:m3 .
docker save -o backend-m3.tar food-delivery-backend:m3
docker save -o frontend-m3.tar food-delivery-frontend:m3
```

Replace both `COMMIT_SHA` values with the same full assessed SHA. Record archive SHA-256 checksums after export (for example, `shasum -a 256 backend-m3.tar frontend-m3.tar` on macOS). Upload the archives and record their public URLs for the independent tester. Create `m3-release` on that same commit only after the required review and release checks; do not label preliminary rehearsal images as the assessed release.

Run one backend process: JSON locks protect threads within one process, not replicas. Each JSON replacement is atomic, but two-file saves are not crash-atomic. Delivery save errors roll the order back; an interrupted move blocks cancellation/reassignment until its original pickup/completion is retried. Checkout similarly recovers a saved order before closing its cart. This package uses local HTTP, demo credentials and a fixed demo signing key; real deployment needs private credentials and transport protection. Imported menus are fictional demo menus. Volumes are preserved rather than automatically migrated to newer seeds.
