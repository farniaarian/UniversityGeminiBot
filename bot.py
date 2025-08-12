# full_debugged_bot.py
import os
import logging
import io
import asyncio
from telegram import Update, InlineKeyboardMarkup, InlineKeyboardButton
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
    ConversationHandler,
    CallbackQueryHandler,
    PicklePersistence,
)
import google.generativeai as genai
from dotenv import load_dotenv
from PyPDF2 import PdfReader
from serpapi import GoogleSearch

# load .env
load_dotenv()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
SERPAPI_API_KEY = os.getenv("SERPAPI_API_KEY")

# logging (DEBUG for diagnosis)
logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler("bot_debug.log"),
        logging.StreamHandler()
    ],
)
logger = logging.getLogger(__name__)

if not all([TELEGRAM_BOT_TOKEN, GOOGLE_API_KEY, SERPAPI_API_KEY]):
    logger.error("Missing one or more API keys in environment.")
    raise ValueError("One or more API keys (TELEGRAM, GOOGLE, SERPAPI) were not found in the .env file.")

genai.configure(api_key=GOOGLE_API_KEY)

ACADEMIC_SYSTEM_INSTRUCTION = (
    "You are an AI assistant named 'Daneshyar,' designed exclusively to answer academic, research, and university-related questions. "
    "Politely decline unrelated questions."
)

SELECTING_ACTION, AWAITING_SEARCH_TOPIC, AWAITING_SUMMARY_TEXT, AWAITING_REWRITE_TEXT, AWAITING_FILE = range(5)

def get_message_target(update: Update):
    # helper to get a message-like object to reply on
    if update.message:
        return update.message
    if update.callback_query:
        return update.callback_query.message
    return None

# Start
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    keyboard = [
        [InlineKeyboardButton("🔍 Live Search for Sources", callback_data="live_search_sources")],
        [InlineKeyboardButton("📄 Summarize File (PDF/TXT)", callback_data="summarize_file")],
        [InlineKeyboardButton("📝 Create Research Outline", callback_data="create_outline")],
        [InlineKeyboardButton("✍️ Rewrite Paragraph", callback_data="rewrite_text")],
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    if 'chat_history' not in context.user_data:
        context.user_data['chat_history'] = []

    text = "Hello! I am 'Daneshyar,' your specialized academic assistant. 🎓\nPlease choose one of the options below:"
    target = get_message_target(update)
    if target:
        await target.reply_text(text, reply_markup=reply_markup)
    logger.debug("Sent start menu to user %s", update.effective_user.id)
    return SELECTING_ACTION

# Button handler with robust logging
async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    try:
        query = update.callback_query
        if not query:
            logger.warning("button_handler called but update.callback_query is None")
            return SELECTING_ACTION

        logger.debug("CallbackQuery received: data=%s from user=%s", query.data, update.effective_user.id)
        await query.answer()  # acknowledge to Telegram (prevents loading spinner)

        action = query.data
        if action == "live_search_sources":
            await query.edit_message_text(text="Please enter the topic you want to search for:")
            return AWAITING_SEARCH_TOPIC
        elif action == "summarize_file":
            await query.edit_message_text(text="Please upload your PDF or TXT file.")
            return AWAITING_FILE
        elif action == "rewrite_text":
            await query.edit_message_text(text="Please send the paragraph that needs to be rewritten:")
            return AWAITING_REWRITE_TEXT
        elif action == "create_outline":
            await query.edit_message_text(text="Send your research topic to create an outline:")
            context.user_data['action_prompt'] = "For a research paper on the following topic, create a standard and detailed outline:"
            return AWAITING_REWRITE_TEXT

        # unknown callback
        logger.warning("Unknown callback data: %s", action)
        await query.edit_message_text("Unknown action. Press /start to begin again.")
        return SELECTING_ACTION

    except Exception as e:
        logger.exception("Exception in button_handler: %s", e)
        # try to inform user
        try:
            if update.callback_query:
                await update.callback_query.message.reply_text(f"Error handling button: {e}")
        except Exception:
            logger.exception("Failed to notify user about the button_handler error.")
        return ConversationHandler.END

# (Other handlers unchanged; include the earlier safe implementations for handle_file, handle_live_search, handle_simple_prompt, send_to_gemini)
# For brevity below, reuse the previously provided robust implementations (make sure to paste them here).
# ... (paste your safe handle_file, handle_live_search, handle_simple_prompt, send_to_gemini) ...

async def clear_history(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.clear()
    target = get_message_target(update)
    if target:
        await target.reply_text("✅ Conversation history has been cleared.")

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    target = get_message_target(update)
    if target:
        await target.reply_text("Operation canceled.")
    return ConversationHandler.END

def main() -> None:
    persistence = PicklePersistence(filepath="bot_persistence.pkl")
    app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).persistence(persistence).build()

    # Conversation handler (same states as before)
    conv_handler = ConversationHandler(
        entry_points=[CommandHandler("start", start)],
        states={
            SELECTING_ACTION: [CallbackQueryHandler(button_handler)],
            AWAITING_SEARCH_TOPIC: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_live_search)],
            AWAITING_FILE: [MessageHandler(filters.Document.ALL, handle_file)],
            AWAITING_REWRITE_TEXT: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_simple_prompt)],
        },
        fallbacks=[CommandHandler("cancel", cancel), CommandHandler("start", start)],
        persistent=True,
        name="main_conversation_handler"
    )

    # add conv handler
    app.add_handler(conv_handler)

    # ALSO add a global CallbackQueryHandler to ensure callback queries are caught (useful for debugging)
    app.add_handler(CallbackQueryHandler(button_handler))

    app.add_handler(CommandHandler("clear", clear_history))

    logger.info("Bot is running... (debug mode)")
    app.run_polling()

if __name__ == "__main__":
    main()