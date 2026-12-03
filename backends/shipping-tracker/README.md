# shipping-tracker

Cloudflare Worker that parses forwarded shipping emails (regex + Cloudflare Workers AI):
- Registers UPS, USPS, FedEx, OnTrac, and DHL tracking numbers on [Ship24](https://www.ship24.com/).
- Tracks **Amazon** orders (`ordered` → `shipped` → `out_for_delivery` → `delivered`) in Cloudflare KV, auto-expiring delivered orders after 7 days.

## Deploy to Cloudflare Workers

```bash
npm install
npx wrangler login
npx wrangler kv namespace create AMAZON_ORDERS
```

Paste the returned KV namespace `id` into `wrangler.toml`, then set secrets and deploy:

```bash
npx wrangler secret put SHIP24_API_KEY
npx wrangler secret put API_TOKEN   # e.g. openssl rand -hex 24
npx wrangler deploy
```

## Gmail Apps Script Setup

1. In Gmail, create two labels: `Shipping Inbox` and `Shipping Processed`.
2. Create a Gmail filter that applies `Shipping Inbox` to shipping emails (e.g. `from:(amazon.com) OR "tracking number" OR "has shipped" OR "out for delivery"`).
3. Go to [script.google.com](https://script.google.com), create a new project, and paste [`scripts/gmail-bridge.gs`](scripts/gmail-bridge.gs).
4. Open **Project Settings → Script Properties** and add:
   - `WORKER_URL`: `https://shipping-tracker.<your-subdomain>.workers.dev`
   - `API_TOKEN`: the same secret you set in Wrangler
5. Run `processShippingEmails()` once manually to authorize Gmail access.
6. Go to **Triggers → Add Trigger**:
   - Function: `processShippingEmails`
   - Event source: **Time-driven** → **Minutes timer** → **Every 5 minutes**

## Endpoints

All endpoints except `/health` require `Authorization: Bearer <API_TOKEN>`:
- `GET /health` — Health check.
- `GET /shipments` — Unified list of active Ship24 + Amazon shipments (with `trackerId`, `trackingNumber`, `carrier`, `itemName`, `store`, `status`, `eta`, `lastLocation`, `events`).
- `GET /shipments.ics?token=<API_TOKEN>` — Subscribable iCalendar (`.ics`) feed with delivered packages on their delivery date and pending packages on their ETA date (also accepts `Authorization: Bearer <API_TOKEN>`).
- `POST /shipments/archive-delivered` — Archives all delivered Ship24 trackers (`isSubscribed: false`) and delivered Amazon orders.
- `POST /ingest/email` — Ingests a forwarded shipping email (supports `?dryRun=true`).
- `GET /amazon` / `POST /amazon/archive-delivered` — Amazon-only KV endpoints.

## Local Development & Tests

```bash
npm test
npm run typecheck
```
