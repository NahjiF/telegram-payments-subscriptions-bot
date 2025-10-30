import os
import stripe
import requests
import json
from datetime import datetime, timedelta
from dotenv import load_dotenv

load_dotenv(".env")

STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY")
COINBASE_API_KEY = os.getenv("COINBASE_API_KEY")
BASE_URL = os.getenv("BASE_URL", "https://example.com")
CURRENCY = os.getenv("CURRENCY", "usd")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

if STRIPE_SECRET_KEY:
    stripe.api_key = STRIPE_SECRET_KEY

# Simple product definitions. Edit this dict to configure which channel a product grants access to.
# channel_id must be the Telegram channel ID (e.g., -1001234567890) where the bot is an admin and can create invite links.
PRODUCTS = {
    "monthly_premium": {
        "name": "Premium Monthly",
        "amount_cents": 499,
        "type": "subscription",  # 'subscription' (recurring monthly) or 'one_time'
        "duration_months": 1,
        "duration_label": "monthly (recurring)",
        "channel_id": -1000000000000
    },
    "3mo_premium": {
        "name": "Premium 3 Months",
        "amount_cents": 1299,
        "type": "one_time",
        "duration_months": 3,
        "duration_label": "3 months",
        "channel_id": -1000000000000
    },
    "6mo_premium": {
        "name": "Premium 6 Months",
        "amount_cents": 2299,
        "type": "one_time",
        "duration_months": 6,
        "duration_label": "6 months",
        "channel_id": -1000000000000
    },
    "lifetime_premium": {
        "name": "Premium Lifetime",
        "amount_cents": 6499,
        "type": "one_time",
        "duration_months": 99999,
        "duration_label": "lifetime",
        "channel_id": -1000000000000
    },
}

PAYMENTS_FILE = "payments.json"
def load_payments():
    try:
        with open(PAYMENTS_FILE, "r") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}

def save_payments(payments):
    with open(PAYMENTS_FILE, "w") as f:
        json.dump(payments, f, indent=2)

# Create Stripe Checkout session. For subscription-type product, create a subscription Checkout.
def create_stripe_checkout(user_id: int, product_id: str):
    product = PRODUCTS[product_id]
    metadata = {"user_id": str(user_id), "product_id": product_id}
    if product["type"] == "subscription":
        # Create price on the fly for monthly recurring
        price = stripe.Price.create(
            unit_amount=product["amount_cents"],
            currency=CURRENCY,
            recurring={"interval": "month", "interval_count": 1},
            product_data={"name": product["name"]},
        )
        session = stripe.checkout.Session.create(
            payment_method_types=["card"],
            mode="subscription",
            line_items=[{"price": price.id, "quantity": 1}],
            success_url=f"{BASE_URL}/payments/success?session_id={{CHECKOUT_SESSION_ID}}&user_id={user_id}",
            cancel_url=f"{BASE_URL}/payments/cancel?user_id={user_id}",
            metadata=metadata,
        )
    else:
        # one-time payment; for multi-month durations we treat as prepay and set duration_months in metadata
        metadata.update({"duration_months": str(product["duration_months"])})
        session = stripe.checkout.Session.create(
            payment_method_types=["card"],
            mode="payment",
            line_items=[{
                "price_data": {
                    "currency": CURRENCY,
                    "product_data": {"name": product["name"]},
                    "unit_amount": product["amount_cents"],
                },
                "quantity": 1,
            }],
            success_url=f"{BASE_URL}/payments/success?session_id={{CHECKOUT_SESSION_ID}}&user_id={user_id}",
            cancel_url=f"{BASE_URL}/payments/cancel?user_id={user_id}",
            metadata=metadata,
        )
    # record pending payment
    payments = load_payments()
    payments[session.id] = {"provider": "stripe", "status": "pending", "user_id": user_id, "product_id": product_id, "created": datetime.utcnow().isoformat()}
    save_payments(payments)
    return session.url, session.id

# Coinbase Commerce charge (one-time only)
def create_coinbase_charge(user_id: int, product_id: str):
    product = PRODUCTS[product_id]
    url = "https://api.commerce.coinbase.com/charges"
    headers = {
        "X-CC-Api-Key": COINBASE_API_KEY,
        "X-CC-Version": "2018-03-22",
        "Content-Type": "application/json",
    }
    data = {
        "name": product["name"],
        "description": f"Payment for {product['name']} by Telegram user {user_id}",
        "local_price": {"amount": f"{product['amount_cents']/100:.2f}", "currency": CURRENCY.upper()},
        "pricing_type": "fixed_price",
        "metadata": {"user_id": str(user_id), "product_id": product_id, "duration_months": str(product["duration_months"])},
        "redirect_url": f"{BASE_URL}/payments/coinbase/success?user_id={user_id}",
        "cancel_url": f"{BASE_URL}/payments/coinbase/cancel?user_id={user_id}",
    }
    resp = requests.post(url, headers=headers, json=data, timeout=30)
    resp.raise_for_status()
    obj = resp.json()
    charge = obj["data"]
    code = charge["code"]
    hosted_url = charge["hosted_url"]
    payments = load_payments()
    payments[code] = {"provider": "coinbase", "status": "pending", "user_id": user_id, "product_id": product_id, "created": datetime.utcnow().isoformat()}
    save_payments(payments)
    return hosted_url, code

# Called by the webhook app when payment is confirmed to grant access (create invite and send to user)
def grant_access_to_user(user_id: int, product_id: str, telegram_bot_token: str):
    from telegram import Bot
    from telegram.error import BadRequest, Unauthorized
    product = PRODUCTS[product_id]
    channel_id = product.get("channel_id")
    if not channel_id:
        return {"error": "product has no channel_id configured"}
    bot = Bot(token=telegram_bot_token)
    # create a single-use invite link that expires after first use (member_limit=1)
    try:
        link = bot.create_chat_invite_link(chat_id=channel_id, member_limit=1)
        invite_url = link.invite_link
    except Exception as e:
        # fallback: send channel id so admin can add manually
        invite_url = None
    # send invite or channel info to user
    try:
        if invite_url:
            bot.send_message(chat_id=user_id, text=f"Thanks — here is your invite link to join: {invite_url}")
        else:
            bot.send_message(chat_id=user_id, text=f"Payment received. Please join the channel: {channel_id} (bot couldn't create an invite link automatically).")
    except Exception as e:
        # can't message user (maybe they didn't start bot). store message for admin to follow up.
        payments = load_payments()
        payments.setdefault("undelivered", []).append({"user_id": user_id, "product_id": product_id, "error": str(e)})
        save_payments(payments)
    return {"ok": True}
