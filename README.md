# fastapi-monobank-payments

Production-ready integration with the [Monobank Acquiring API](https://api.monobank.ua/docs/acquiring.html). Distilled from a live SaaS that processes hundreds of UAH payments per day.

What makes this different from a 5-line `httpx.post()` snippet:

- **ECDSA signature verification** on the webhook (no, you can't trust the body alone)
- **Idempotent invoice creation** keyed by your internal `reference` — restarted process, double-clicked button, retried request: still one invoice
- **Idempotent webhook handling** — Monobank retries webhooks aggressively, your DB writes must be safe
- **Public-key caching** with TTL — fetch the key once per hour, not on every webhook
- **Race-condition-safe payment confirmation** using `INSERT ... ON CONFLICT DO NOTHING`
- **Type-safe** Pydantic models for every request/response shape

## What it does NOT do

- No Hold-then-Capture (only one-shot charges) — easy to add, removed for clarity
- No 3DS handling on your side (Monobank handles 3DS via redirect to its hosted page)
- No refunds API (separate endpoint, different signature scope — see Monobank docs)

## Quickstart

```bash
git clone https://github.com/Ralphcode-collab/fastapi-monobank-payments
cd fastapi-monobank-payments
cp .env.example .env
# get a real X-Token from https://api.monobank.ua/
docker compose up -d postgres
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

Create an invoice:

```bash
curl -X POST http://localhost:8000/invoice \
  -H 'Content-Type: application/json' \
  -d '{"reference": "order_42", "amount_uah": 199, "redirect_url": "https://example.com/thanks"}'
```

You'll get `{"invoice_url": "https://pay.monobank.ua/...", "invoice_id": "..."}` and a row in the `payments` table with status `created`.

## Webhook setup

Monobank POSTs status updates to whatever URL you set in `webHookUrl` when creating the invoice. The endpoint is `POST /webhook/monobank`. The middleware extracts `X-Sign`, fetches the merchant public key (cached), verifies ECDSA, and only then dispatches.

If verification fails — 400. Always. No retry for unsigned attempts.

## Project layout

```
app/
├── main.py        FastAPI app, routes, lifespan
├── config.py      Settings via pydantic-settings
├── monobank.py    Async client: invoice/create, pubkey, signature verify
├── webhooks.py    Webhook payload parser + idempotent confirm
└── db.py          SQLAlchemy 2.x: payments table
tests/
├── test_signature.py     ECDSA verification round-trip
└── test_monobank_client.py  Mocked invoice creation flow
```

## Status flow

```
created  →  processing  →  success
                       ↘   failure
                       ↘   expired
created  →  reversed   (cancelled before completion)
```

Webhook may deliver intermediate states. We only mark `paid=True` once on `success` and never undo.

## Watch-outs (things that bit me in production)

1. **Don't trust the `amount` in the webhook payload alone.** Always cross-check against your stored `expected_amount` for that `reference`. Otherwise a malicious actor with a crafted invoice could "pay" 1 UAH and your code would mark the order as paid.
2. **Monobank caches the public key for ~1 hour after rotation.** If your verification suddenly fails after key rotation, force-refresh the cached pubkey.
3. **The `redirectUrl` is plain HTTP-friendly** — but most browsers will warn on cross-protocol redirects, so always use HTTPS in production.
4. **Webhook retries** — Monobank retries up to 5 times with exponential backoff. Make sure your handler returns 200 fast (under 5s) and does the heavy work async.

## License

MIT. Use it however you want.
