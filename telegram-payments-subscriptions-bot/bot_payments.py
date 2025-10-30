import os
import logging
import json
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Bot
from telegram.ext import ApplicationBuilder, CommandHandler, CallbackQueryHandler, ContextTypes
from dotenv import load_dotenv
from helpers import create_stripe_checkout, create_coinbase_charge, PRODUCTS, PAYMENTS_FILE, save_payments, load_payments

load_dotenv(".env")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
if not TELEGRAM_BOT_TOKEN:
    raise RuntimeError("TELEGRAM_BOT_TOKEN missing in .env")

bot = Bot(token=TELEGRAM_BOT_TOKEN)
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

async def start(update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Welcome! Use /buy to purchase access. Products include monthly, 3mo, 6mo, and lifetime options.")

async def buy(update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = []
    for pid, meta in PRODUCTS.items():
        # show product with pricing and duration
        label = f"{meta['name']} — ${meta['amount_cents']/100:.2f} — {meta.get('duration_label','one-time')}"
        keyboard.append([InlineKeyboardButton(label, callback_data=f"buy|{pid}")])
    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text("Choose a product to buy:", reply_markup=reply_markup)

async def callback_router(update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    parts = data.split("|")
    if parts[0] == "buy":
        product_id = parts[1]
        kb = [
            [InlineKeyboardButton("Pay with Card (Stripe)", callback_data=f"pay|stripe|{product_id}")],
            [InlineKeyboardButton("Pay with Crypto (Coinbase)", callback_data=f"pay|coinbase|{product_id}")],
        ]
        await query.edit_message_text(f"You selected: {PRODUCTS[product_id]['name']}\nChoose payment method:", reply_markup=InlineKeyboardMarkup(kb))
    elif parts[0] == "pay":
        provider = parts[1]
        product_id = parts[2]
        user_id = query.from_user.id
        try:
            if provider == "stripe":
                url, session_id = create_stripe_checkout(user_id, product_id)
                text = f"Open this Stripe checkout to pay: {url}\n\nAfter payment completes you'll receive access via Telegram."
            else:
                url, charge_id = create_coinbase_charge(user_id, product_id)
                text = f"Open this Coinbase Commerce page to pay with crypto: {url}\n\nAfter payment completes you'll receive access via Telegram."
            await query.edit_message_text(text)
        except Exception as e:
            logger.exception("Payment creation failed")
            await query.edit_message_text(f"Failed to create payment: {e}")

async def status(update, context: ContextTypes.DEFAULT_TYPE):
    args = context.args
    if not args:
        await update.message.reply_text("Usage: /status <payment_id>")
        return
    pid = args[0]
    payments = load_payments()
    p = payments.get(pid)
    if not p:
        await update.message.reply_text("Payment ID not found.")
        return
    await update.message.reply_text(json.dumps(p, indent=2))

def main():
    app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("buy", buy))
    app.add_handler(CommandHandler("status", status))
    app.add_handler(CallbackQueryHandler(callback_router))
    print("Bot started. Press Ctrl+C to stop.")
    app.run_polling()

if __name__ == "__main__":
    main()
