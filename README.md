# Pharmacy Management System

Web software for a pharmacy chain: one main branch (central warehouse) supplying 20+ branches.
Phase 1 covers **inventory with batches and expiry, branch transfers, and POS billing**, with
**real-time updates** across all branches.

Stack: Vue 3 · Django 5 + Django REST Framework · Django Channels · PostgreSQL 16 · Redis 7 · Celery · Docker.

---

## 1. Run it

You need **Docker** and **Docker Compose** on a Linux server or your computer.

```bash
cp .env.example .env        # then edit passwords / domain in .env
make init                   # build, create database tables, start, load demo data
```

Without `make` (for example on Windows PowerShell), run the same steps by hand. Type each command on ONE line; do not copy a trailing `\`:

```bash
docker compose build
docker compose up -d db redis
docker compose run --rm -e RUN_MIGRATIONS=0 -v ./backend:/app backend python manage.py makemigrations core accounts catalog inventory transfers sales vendors online returns
docker compose build backend celery celery-beat
docker compose up -d
docker compose exec backend python manage.py seed_demo
```

Open **http://localhost** (or your server's address).

| Address | What |
| --- | --- |
| `/` | The app (staff login) |
| `/admin/` | Django admin (log in as `owner`) |
| `/api/docs/` | Interactive API documentation |

### Demo logins (password `demo1234`)

| Username | Role | Branch |
| --- | --- | --- |
| `owner` | Owner (sees everything) | Main |
| `homanager` | Head-office manager | Main |
| `warehouse` | Warehouse staff | Main |
| `manager_dhn` / `cashier_dhn` | Branch manager / cashier | Dhanmondi |
| `manager_mrp` / `cashier_mrp` | Branch manager / cashier | Mirpur |
| `manager_utr` / `cashier_utr` | Branch manager / cashier | Uttara |

**Try the real-time part:** open two browser windows, log in as `owner` in one (Dashboard) and
`cashier_dhn` in the other (POS). Make a sale — the owner's dashboard updates instantly.
Then log in as `manager_dhn`, request stock under **Transfers**, and watch it appear for
`homanager` to approve and `warehouse` to dispatch.

---

## 2. Inventory

**Inventory**
- Products with generic name, strength, form, pack, manufacturer, prescription (Rx) and cold-chain flags.
- Stock is held **per branch, per batch**, each batch with its own expiry date, cost and MRP.
- **FEFO** (first expiry, first out) for every sale and transfer; expired stock can never be sold.
- Stock can never go negative (locked rows + database constraint).
- Every movement is written to an append-only **stock ledger** (who, what, when, why).
- Receive stock from suppliers (goods receipt) at the main branch.
- Manual adjustments (damage, expiry write-off, count correction) need a manager and a reason.
- Expiry view (30/60/90/180 days) and low-stock filter.

**Branch transfers**
`Requested → Approved → Dispatched → Received` (or Rejected / Cancelled)
- Branch manager requests; head office approves (can change quantities); warehouse dispatches
  (system picks earliest-expiry batches); branch confirms receipt and records any shortage.
- Shortages flag the transfer for head office.

**POS billing**
- Search by name, generic, SKU or scan a barcode; keyboard friendly.
- Shows live stock; "check other branches" when an item is out.
- Rx items need "prescription checked" ticked.
- Cash (with change), card, bKash, Nagad (transaction ID required).
- Discount limits per role (cashier 5%, branch manager 15% — change in Settings).
- Printable receipt with batch and expiry. Managers can void same-day sales (stock goes back).

**Real-time (WebSockets)**
- Stock quantities, sales, transfer status and alerts push to every open screen instantly.
- Nightly expiry scan and hourly low-stock scan (Celery) send alerts.

**Business settings** (owner can change without a developer, in `/admin/` → Settings)

| Key | Default |
| --- | --- |
| `customer_return_days` | 3 |
| `customer_return_deduction_pct` | 10 |
| `vendor_return_days` | 15 |
| `max_discount_pct` | CASHIER 5, BRANCH_MANAGER 15, MANAGER_HO 25, OWNER 100 |
| `expiry_alert_days` | 90, 60, 30 |

(Return settings are already stored; the returns screens arrive in Phase 3.)

---

## 2b. Vendors (wholesale)

- **Vendor accounts** with a price group (e.g. Gold 18% off MRP, Silver 14%), optional fixed price per product,
  credit limit and payment terms. Created in *Vendors & dues*; give a vendor a **portal login** in the same form.
- **Vendor portal** (vendor login sees only this): search catalogue with *their* price and warehouse availability,
  place orders, track status live, cancel before confirmation, see balance, credit left, overdue and statement.
- **Order flow:** Placed → Confirmed (head office; can reduce quantities; going over the credit limit is flagged
  and logged as an override) → Dispatched (warehouse; packs earliest expiry first from the main branch and posts the
  invoice to the vendor's account) → Delivered. Reject / cancel before dispatch.
- **Accounts:** append-only vendor ledger (invoice, payment, opening balance), payments by cash/bank/bKash/Nagad/cheque,
  **ageing** report (not yet due, 1–30, 31–60, 60+ days late). Payments clear the oldest invoices first.
- A morning Celery job alerts head office and the vendor about overdue money.
- Demo vendor logins (password `demo1234`): `vendor_v001`, `vendor_v002`, `vendor_v003`.

### Importing your real data

Use the CSV templates in `backend/import_templates/` (Excel: *Save As → CSV UTF-8*). Always run without `--apply`
first; it lists every problem row and saves nothing.

```bash
docker compose cp products.csv backend:/tmp/products.csv
docker compose exec backend python manage.py import_products /tmp/products.csv            # check
docker compose exec backend python manage.py import_products /tmp/products.csv --apply    # save

docker compose cp opening_stock.csv backend:/tmp/opening_stock.csv
docker compose exec backend python manage.py import_stock /tmp/opening_stock.csv --user owner          # check
docker compose exec backend python manage.py import_stock /tmp/opening_stock.csv --user owner --apply  # save
```

Import stock only once per file: quantities are added to what is already there. To start clean for real use,
skip `seed_demo` (or reset with `docker compose down -v`).

## 2c. Online shop, payments, delivery, returns

**Customer shop** at `/shop` (no login to browse): search, cart, sign up with a mobile number, checkout, order tracking
that updates live, cancel before preparation, wallet credit.
- Stock is **reserved at checkout** (earliest expiry first from the main branch). Card / mobile-money orders that are
  not paid within 30 minutes are cancelled automatically and the stock is released (setting `unpaid_order_minutes`).
- **Prescription medicines:** the customer uploads a photo/PDF; a pharmacist (cashier, branch manager or head office)
  approves or rejects it under *Online orders* before the order can be confirmed. Prescriptions are private.
- Delivery fee and free-delivery level are settings (`delivery_fee` 60, `free_delivery_above` 1000).

**Staff flow** (*Online orders*): Placed → Confirmed → Packed → Out for delivery (choose a rider) → Delivered.
Riders (`rider1`) see only their own deliveries; for cash on delivery the exact amount must be entered before the
order can be marked delivered. "Could not deliver" puts the stock back.

**Payments**
| Method | Status |
| --- | --- |
| Cash on delivery | Ready |
| Card, bKash, Nagad **through SSLCommerz** | Written against SSLCommerz's documented API; needs your store id / password (sandbox first) |
| bKash direct (tokenized checkout) | Written against bKash's documented API; needs your merchant keys |
| Nagad direct | **Not built** (needs Nagad's merchant keys and signing); use SSLCommerz for Nagad meanwhile |
| Test mode | `PAYMENT_GATEWAY_MODE=mock` shows a pretend pay page. **Set `live` before real customers.** |

A payment is only marked paid after the server confirms it with the gateway (amount and order checked), never from the
browser's word alone. The gateway code could not be tested against the real gateways here: test every method in the
gateways' sandboxes with small amounts before launch, and add your public address in `PUBLIC_URL` so the gateways can
call back.

**Returns** (*Returns & refunds*; settings in `/admin/` → Settings)
| Who | Window | Deduction | Refund goes to |
| --- | --- | --- | --- |
| Online customer | 3 days from delivery | 10% (delivery fee not refunded) | bKash/card (accountant pays), cash, or store wallet |
| Counter customer | 3 days from purchase | 10% | Cash at the till, or accountant for card/mobile money |
| Vendor | 15 days from delivery | vendor group's setting (default 0%) | Credit note on the vendor's account (automatic) |

Not returnable: cold-chain items, items flagged non-returnable, batches expiring within 30 days. Flow: request →
manager approves → goods come back and are **inspected** (good items return to stock; damaged/expired are written off;
not-accepted items get no refund) → refund created. The system refuses requests after the window ends.
The accountant's *Refunds to pay* list shows what must be sent back and is marked paid with a reference.

New demo logins (password `demo1234`): rider `rider1`; shop customer `01711111111`.

## 2d. Reports, exports, offline billing

### Reports (menu: Reports)
Owner / head office / accountant see all branches. A branch manager sees only their own branch.

| Report | What it answers |
|---|---|
| Sales and profit | Revenue, discount, cost and profit by day, branch or channel (Counter, Online, Vendor) |
| Top products | Best sellers by revenue, units or profit |
| Stock value and expiry risk | Money tied up in stock per branch, and how much expires soon |
| Day-end cash and sales | Per cashier and payment method; the cash that should be in the till |
| Vendor dues and ageing | Who owes what, and how late |
| Reorder list | Items below reorder level, with a suggested order quantity |

Each report downloads as **Excel** (with live totals), **PDF** or **CSV**. The API is the same: `GET /api/v1/reports/<name>/?from=2026-12-01&to=2026-12-31&format=xlsx`.

How the numbers are counted:
- Counter sales count on the sale date. Online orders count when **delivered**. Vendor orders count when **dispatched**.
- Cost is the purchase price of the exact batch sold. Profit = revenue minus cost.
- Refunds are shown in the report subtitle and are **not** subtracted from profit.
- Online delivery fees are not counted as revenue.
- The PDF uses a plain font, so Bengali text will not show in PDF files (Excel and CSV are fine). Ask for a Bengali-font PDF if you need it.

### Offline billing
When a branch loses internet, the POS screen keeps working:
1. While online, the POS saves a copy of the product list and this branch's stock inside the browser (refreshed every 10 minutes). Open POS once while online on each till.
2. Offline, the cashier searches that copy, bills as normal and prints a **temporary receipt** (`OFFLINE-...`).
3. Sales wait on that computer. When the internet returns they are sent automatically, oldest first, and get a real invoice number. The sale keeps its original time.
4. Sending the same sale twice never bills twice (each sale has a unique id).
5. If the server refuses a sale (the stock is gone, discount too high), it is shown in a red **conflict** box. The goods have already left, so a manager decides: lower the discount and retry, retry after stock is received, or discard.

Limits you should know:
- The queue lives in that one browser. Do not clear browser data or switch computers while sales are waiting.
- Offline prices and stock may be slightly old. Final batch and price are set when the sale syncs, so the printed temporary receipt can differ a little from the final invoice.
- Sales older than 7 days are refused; head office must enter them.
- The app opens offline only after it has been opened once online (a service worker keeps the app files). It works in the production build, not in `make dev`.
- Online and vendor orders and returns need internet; only counter billing is offline.

After pulling this phase run `make migrations && make migrate` (adds fields to Sale). Rebuild the images so the new packages install: `docker compose build`.

## 3. Project layout

```
backend/
  config/            settings, URLs, ASGI (HTTP + WebSocket), Celery
  apps/core/         settings, audit log, running numbers, real-time push, dashboard, demo data
  apps/accounts/     branches, users, roles
  apps/catalog/      products, categories, manufacturers (fast fuzzy search)
  apps/inventory/    batches, stock, ledger, goods receipts, adjustments, expiry tasks
  apps/transfers/    branch transfer workflow
  apps/sales/        POS sales and voids
  apps/vendors/      vendors, price groups, orders, ledger, payments, ageing, vendor portal API
  apps/online/       customers, shop API, checkout, gateways, prescriptions, delivery
  apps/returns/      customer / counter / vendor returns, inspection, refunds
frontend/
  src/views/         Login, Dashboard, POS, Sales, Stock, Transfers, ReceiveStock
  src/stores/        auth (JWT) and live (WebSocket)
  nginx.conf         serves the app, proxies /api /ws /admin to Django
docker-compose.yml   db, redis, backend, celery, celery-beat, frontend
```

All stock changes go through `apps/inventory/services.py` — never edit `Stock` rows directly.

---

## 4. Developing locally (without Docker for the app)

```bash
# start only the database and Redis
docker compose up -d db redis

# backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export POSTGRES_HOST=localhost REDIS_URL=redis://localhost:6379 DJANGO_DEBUG=true
python manage.py makemigrations core accounts catalog inventory transfers sales vendors online returns
python manage.py migrate
python manage.py seed_demo
uvicorn config.asgi:application --reload --port 8000

# frontend (another terminal)
cd frontend
npm install
npm run dev        # http://localhost:5173
```

For local development, publish the db/redis ports by adding `ports: ["5432:5432"]` and
`ports: ["6379:6379"]` to those services in `docker-compose.yml`.

---

## 5. Going live checklist

- [ ] Strong `DJANGO_SECRET_KEY` and `POSTGRES_PASSWORD` in `.env`; `DJANGO_DEBUG=false`.
- [ ] Your domain in `DJANGO_ALLOWED_HOSTS` and `DJANGO_CSRF_TRUSTED_ORIGINS`.
- [ ] HTTPS in front (e.g. Caddy or Certbot + Nginx on the host) — WebSockets then use `wss://`.
- [ ] Nightly `pg_dump` backups copied off the server, and a test restore each month.
- [ ] Commit the generated `backend/apps/*/migrations/` files to git.
- [ ] Set `PAYMENT_GATEWAY_MODE=live`, `PUBLIC_URL` and gateway keys; test each payment method in the gateway sandbox.
- [ ] Replace demo data: import your real products, branches and opening stock.

## 6. Next phases

- **Phase 2 (included):** vendor portal, price tiers, credit limits, ledger, ageing, data import.
- **Phase 3 (included):** online shop, COD / SSLCommerz / bKash, delivery, returns and refunds.
- **Phase 4 (included):** owner dashboard and reports, Excel/PDF/CSV export, offline POS mode.
- **Later ideas:** SMS campaigns and reminders, Bengali PDF fonts, Nagad direct integration, barcode label printing, supplier purchase orders, load testing with your real data volume.
