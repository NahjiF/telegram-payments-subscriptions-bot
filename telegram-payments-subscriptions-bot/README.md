# Telegram Payments & Subscriptions Bot with Channel Access

This repository implements a Telegram bot + webhook receiver to accept payments (Stripe + Coinbase Commerce),
grant buyers access to Telegram channels (via invite links), and supports:
- Monthly recurring subscriptions (Stripe)
- Prepaid durations: 3 months, 6 months (one-time Stripe or Coinbase)
- Lifetime access (one-time)
- Automatic invite link send to purchaser on successful payment

## How it works (high level)
- `bot_payments.py` — Telegram bot interface for users. `/buy` shows products and starts a checkout.
- `helpers.py` — product configuration, checkout creation helpers, and `grant_access_to_user` which creates invite links and messages users.
- `app.py` — Flask webhook receiver for Stripe and Coinbase; marks payments as paid and calls `grant_access_to_user`.

## Configure products / channels
Open `helpers.py` and edit the `PRODUCTS` dict. Each product must set `channel_id` to the Telegram channel's numeric ID (e.g., -1001234567890).
Make sure the bot is an admin in that channel with permission to create invite links.

## Setup

1. Install requirements
```bash
pip install -r requirements.txt
```

2. Copy `.env.example` to `.env` and fill keys and `BASE_URL` (you can use ngrok for local testing).

3. Start Flask app (publicly reachable):
```bash
python app.py
```

4. Start the Telegram bot:
```bash
python bot_payments.py
```

5. Use `/buy` to test payments. After successful payment the bot will attempt to create a single-use invite and message the buyer.

## Notes & Security
- **Do not** commit real API keys. Keep `.env` local and add to `.gitignore`.
- For production you should verify webhook signatures (`STRIPE_WEBHOOK_SECRET`, Coinbase verification) — example shows basic flow.
- Bots cannot message users who have never started a conversation with the bot; instruct users to /start the bot before paying so they can receive invite links.
- For Stripe subscriptions, the webhook handles `checkout.session.completed` and `invoice.payment_succeeded` events. You can expand logic to extend access on renewals.
- This example uses a `payments.json` file for simplicity. For production, use a database (Postgres/SQLite) and secure background workers.
