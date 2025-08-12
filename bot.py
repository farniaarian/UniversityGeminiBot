import os
import logging
import asyncio
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
    ConversationHandler
)
import google.generativeai as genai
from serpapi import GoogleSearch
from dotenv import load_dotenv

# -------------------
# Logging
# -------------------
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)

# -------------------
# Load environment variables
# -------------------
load_dotenv()
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
SERP_API_KEY = os.getenv("SERP_API_KEY")

if not TELEGRAM_TOKEN or not GEMINI_API_KEY or not SERP_API_KEY:
    raise ValueError("Please set TELEGRAM_TOKEN, GEMINI_API_KEY, and SERP_API_KEY in .env")

# -------------------
# Configure Gemini
# -------------------
genai.configure(api_key=GEMINI_API_KEY)
gemini_model = genai.GenerativeModel("gemini-1.5-flash")

# -------------------
# Conversation states
# -------------------
AWAITING_SEARCH_TOPIC = 1

# -------------------
# Commands & Handlers
# -------------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [
        [InlineKeyboardButton("🔍 Live Search", callback_data="live_search")],
        [InlineKeyboardButton("💡 Ask Gemini", callback_data="ask_gemini")],
        [InlineKeyboardButton("📄 PDF to Text", callback_data="pdf_to_text")],
        [InlineKeyboardButton("ℹ About", callback_data="about")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await update.message.reply_text(
        "سلام! 👋 من بات هوش مصنوعی شما هستم.\n\n"
        "لطفاً یکی از گزینه‌های زیر را انتخاب کنید:",
        reply_markup=reply_markup
    )

# -------------------
# Button clicks
# -------------------
async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "live_search":
        await query.edit_message_text("🔍 لطفاً موضوعی که می‌خواهید جستجو کنم را بفرستید:")
        return AWAITING_SEARCH_TOPIC

    elif query.data == "ask_gemini":
        await query.edit_message_text("💡 سوال خود را بفرستید تا از Gemini بپرسم:")
        context.user_data["mode"] = "ask_gemini"
        return

    elif query.data == "pdf_to_text":
        await query.edit_message_text("📄 لطفاً فایل PDF خود را ارسال کنید.")
        context.user_data["mode"] = "pdf_to_text"
        return

    elif query.data == "about":
        await query.edit_message_text("🤖 این یک بات نمونه است که از Gemini و Google Search API استفاده می‌کند.")
        return

# -------------------
# Live search handler
# -------------------
async def handle_live_search(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.message.text
    await update.message.reply_text(f"⏳ در حال جستجو برای: {query}")

    try:
        search = GoogleSearch({
            "q": query,
            "api_key": SERP_API_KEY
        })
        results = search.get_dict()

        if "organic_results" in results:
            text_results = "\n".join(
                [f"{r['title']}\n{r['link']}" for r in results["organic_results"][:5]]
            )
            await update.message.reply_text(f"🔎 نتایج برتر:\n\n{text_results}")
        else:
            await update.message.reply_text("❌ نتیجه‌ای یافت نشد.")

    except Exception as e:
        logging.error(f"Search error: {e}")
        await update.message.reply_text("⚠ خطا در جستجو.")

    return ConversationHandler.END

# -------------------
# Ask Gemini handler
# -------------------
async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    mode = context.user_data.get("mode")

    if mode == "ask_gemini":
        question = update.message.text
        await update.message.reply_text("⏳ در حال پرسیدن از Gemini...")

        try:
            response = await asyncio.to_thread(gemini_model.generate_content, question)
            answer = getattr(response, "text", None) or "⚠ پاسخی دریافت نشد."
            await update.message.reply_text(answer)
        except Exception as e:
            logging.error(f"Gemini error: {e}")
            await update.message.reply_text("⚠ خطا در ارتباط با Gemini.")

    elif mode == "pdf_to_text":
        await update.message.reply_text("📄 لطفاً فایل PDF را ارسال کنید.")

    else:
        await update.message.reply_text("❓ لطفاً یک گزینه را از منوی اصلی انتخاب کنید.")

# -------------------
# Main function
# -------------------
def main():
    app = ApplicationBuilder().token(TELEGRAM_TOKEN).build()

    conv_handler = ConversationHandler(
        entry_points=[CommandHandler("start", start), CallbackQueryHandler(button_handler)],
        states={
            AWAITING_SEARCH_TOPIC: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, handle_live_search)
            ]
        },
        fallbacks=[CommandHandler("start", start)],
        allow_reentry=True
    )

    app.add_handler(conv_handler)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    logging.info("Bot is running...")
    app.run_polling()

if __name__ == "__main__":
    main()