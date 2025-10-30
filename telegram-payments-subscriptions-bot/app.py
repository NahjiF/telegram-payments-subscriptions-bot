import os
import json
from flask import Flask, request, jsonify
from dotenv import load_dotenv
import stripe
from datetime import datetime, timedelta
from helpers import load_payments, save_payments, PRODUCTS, grant_access_to_user
from dotenv import load_dotenv

load_dotenv(".env")
STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY")
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET")  # optional
COINBASE_WEBHOOK_SECRET = os.getenv("COINBASE_WEBHOOK_SECRET")  # optional
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

if STRIPE_SECRET_KEY:
    stripe.api_key = STRIPE_SECRET_KEY

app = Flask(__name__)

def mark_payment_paid(payment_id, provider, extra):
    payments = load_payments()
    payments.setdefault(payment_id, {}).update({"status": "paid", "provider": provider, "paid_at": datetime.utcnow().isoformat(), **extra})
    save_payments(payments)

@app.route("/webhook/stripe", methods=["POST"])
def stripe_webhook():
    payload = request.data
    sig_header = request.headers.get("Stripe-Signature", None)
    event = None
    try:
        if STRIPE_WEBHOOK_SECRET:
            event = stripe.Webhook.construct_event(payload, sig_header, STRIPE_WEBHOOK_SECRET)
        else:
            event = json.loads(payload)
    except Exception as e:
        return jsonify({"error": str(e)}), 400

    etype = event.get("type")
    data = event.get("data", {}).get("object", {})

    # Handle checkout.session.completed for both payment and subscription checkouts
    if etype == "checkout.session.completed":
        session = data
        session_id = session.get("id")
        metadata = session.get("metadata", {}) or {}
        user_id = int(metadata.get("user_id", 0))
        product_id = metadata.get("product_id")
        # If subscription mode: subscription id is in session.subscription
        if session.get("mode") == "subscription" or session.get("subscription"):
            sub_id = session.get("subscription")
            # retrieve subscription to get current_period_end
            sub = stripe.Subscription.retrieve(sub_id)
            current_period_end = sub.current_period_end
            # mark payment and subscription
            mark_payment_paid(session_id, "stripe_subscription", {"subscription_id": sub_id, "current_period_end": datetime.utcfromtimestamp(current_period_end).isoformat(), "product_id": product_id, "user_id": user_id})
            # grant access immediately (for recurring monthly, grant access now; renewal handled by stripe events)
            grant_access_to_user(user_id, product_id, TELEGRAM_BOT_TOKEN)
        else:
            # one-time payment; check duration_months in metadata or product config
            duration_months = int(metadata.get("duration_months") or PRODUCTS.get(product_id, {}).get("duration_months", 0))
            expires_at = None
            if duration_months and duration_months < 9999:
                expires_at = (datetime.utcnow() + timedelta(days=30*duration_months)).isoformat()
            mark_payment_paid(session_id, "stripe_payment", {"product_id": product_id, "user_id": user_id, "duration_months": duration_months, "expires_at": expires_at})
            grant_access_to_user(user_id, product_id, TELEGRAM_BOT_TOKEN)

    # handle invoice.payment_succeeded (recurring charges) to extend access or confirm renewal
    if etype == "invoice.payment_succeeded":
        invoice = data
        sub_id = invoice.get("subscription")
        # find payment by subscription id in stored payments (basic search)
        payments = load_payments()
        for pid, p in payments.items():
            if p.get("subscription_id") == sub_id or p.get("subscription_id") == invoice.get("subscription"):
                # extend or refresh last paid time
                p["last_invoice_paid_at"] = datetime.utcnow().isoformat()
                save_payments(payments)
                # You may want to notify user or re-grant access.
    return jsonify({"received": True})

@app.route("/webhook/coinbase", methods=["POST"])
def coinbase_webhook():
    payload = request.get_data()
    event = None
    try:
        event = json.loads(payload)
    except Exception as e:
        return jsonify({"error": "invalid payload"}), 400
    # Coinbase event structure: event.type and event.data.code
    etype = event.get("event", {}).get("type") or event.get("type")
    data = event.get("event", {}).get("data") or event.get("data")
    if data:
        code = data.get("code")
        metadata = data.get("metadata", {}) or {}
        user_id = int(metadata.get("user_id", 0))
        product_id = metadata.get("product_id")
        if "charge:confirmed" in etype:
            # mark as paid and grant access
            mark_payment_paid(code, "coinbase", {"product_id": product_id, "user_id": user_id})
            grant_access_to_user(user_id, product_id, TELEGRAM_BOT_TOKEN)
    return jsonify({"received": True})

if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    app.run(host="0.0.0.0", port=port)
