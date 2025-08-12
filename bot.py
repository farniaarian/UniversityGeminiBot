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

# --- Load environment variables from .env file ---
load_dotenv()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
SERPAPI_API_KEY = os.getenv("SERPAPI_API_KEY")

# --- Configure logging ---
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
    handlers=[
        logging.FileHandler("bot.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# --- Check API keys ---
if not all([TELEGRAM_BOT_TOKEN, GOOGLE_API_KEY, SERPAPI_API_KEY]):
    raise ValueError("One or more API keys (TELEGRAM, GOOGLE, SERPAPI) were not found in the .env file.")

# --- Configure Gemini ---
genai.configure(api_key=GOOGLE_API_KEY)

# --- System Prompt ---
ACADEMIC_SYSTEM_INSTRUCTION = (
    "You are an AI assistant named 'Daneshyar,' designed exclusively to answer academic, research, and university-related questions. "
    "Your duty is to assist students and researchers with finding resources, writing papers, analyzing data, and similar topics. "
    "Politely decline to answer any unrelated questions (e.g., general knowledge, humor, politics, personal matters). "
    "If the user asks an unrelated question, remind them that you are a specialized academic assistant and encourage them to ask a scientific question."
)

# --- Conversation States ---
SELECTING_ACTION, AWAITING_SEARCH_TOPIC, AWAITING_SUMMARY_TEXT, AWAITING_REWRITE_TEXT, AWAITING_FILE = range(5)


# --- Helper: get correct message target ---
def get_message_target(update: Update):
    if update.message:
        return update.message
    elif update.callback_query:
        return update.callback_query.message
    return None


# --- Start Command ---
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

    message_text = (
        "Hello! I am 'Daneshyar,' your specialized academic assistant. 🎓\n"
        "Please choose one of the options below:"
    )

    target = get_message_target(update)
    if target:
        await target.reply_text(message_text, reply_markup=reply_markup)

    return SELECTING_ACTION


# --- Button Handler ---
async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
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

    return SELECTING_ACTION


# --- File Handler ---
async def handle_file(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    document = update.message.document
    if not document or not document.file_name.lower().endswith(('.pdf', '.txt')):
        await update.message.reply_text("Unsupported file format. Please send a PDF or TXT file.")
        return AWAITING_FILE

    processing_msg = await update.message.reply_text("⏳ Processing file...")
    try:
        file = await document.get_file()
        file_content_bytes = await file.download_as_bytearray()
        file_stream = io.BytesIO(file_content_bytes)

        extracted_text = ""
        if document.file_name.lower().endswith('.pdf'):
            reader = PdfReader(file_stream)
            for page in reader.pages:
                text = page.extract_text() or ""
                extracted_text += text + "\n"
        else:  # .txt
            extracted_text = file_stream.read().decode('utf-8', errors='ignore')

        if not extracted_text.strip():
            await processing_msg.edit_text("No text could be found in the file, or the file is unreadable.")
            return ConversationHandler.END

        await processing_msg.edit_text("✅ File processed. Summarizing...")
        prompt = f"Please summarize the following text and present its key points as a scientific abstract:\n\n---\n{extracted_text[:20000]}\n---"
        await send_to_gemini(update, context, prompt)

    except Exception as e:
        logger.error(f"Error handling file: {e}")
        await processing_msg.edit_text(f"An error occurred while processing the file: {e}")

    await update.message.reply_text("Press /start to begin again.")
    return ConversationHandler.END


# --- Live Search Handler ---
async def handle_live_search(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user_topic = update.message.text
    await update.message.reply_text(f"⏳ Searching Google Scholar for: \"{user_topic}\"...")
    try:
        params = {
            "engine": "google_scholar",
            "q": user_topic,
            "api_key": SERPAPI_API_KEY
        }
        search = GoogleSearch(params)
        results = search.get_dict()

        if "error" in results:
            await update.message.reply_text(f"Search API error: {results['error']}")
            return ConversationHandler.END

        organic_results = results.get("organic_results", [])
        if not organic_results:
            await update.message.reply_text("No results found. Please try another topic.")
            return ConversationHandler.END

        search_summary = ""
        for i, result in enumerate(organic_results[:5]):
            title = result.get("title", "No Title")
            link = result.get("link", "No Link")
            snippet = result.get("snippet", "No Snippet")
            search_summary += f"Source {i+1}:\nTitle: {title}\nSummary: {snippet}\nLink: {link}\n\n"

        prompt = (
            f"Based on the following live search results from Google Scholar about '{user_topic}', please provide a scientific and accurate summary. "
            "Analyze and introduce the most important sources.\n\n"
            "--- Search Results ---\n"
            f"{search_summary}\n"
            "--- End of Results ---"
        )
        await update.message.reply_text("✅ Results found. Analyzing...")
        await send_to_gemini(update, context, prompt)

    except Exception as e:
        logger.error(f"Error in live search: {e}")
        await update.message.reply_text(f"An error occurred during the live search: {e}")

    await update.message.reply_text("Press /start to begin again.")
    return ConversationHandler.END


# --- Simple Prompt Handler ---
async def handle_simple_prompt(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user_text = update.message.text
    base_prompt = context.user_data.pop('action_prompt', user_text)

    if base_prompt != user_text:
        full_prompt = f"{base_prompt}\n\n{user_text}"
    else:
        full_prompt = user_text

    await update.message.reply_text("⏳ Processing...")
    await send_to_gemini(update, context, full_prompt)

    await update.message.reply_text("Press /start to begin again.")
    return ConversationHandler.END


# --- Gemini Request ---
async def send_to_gemini(update: Update, context: ContextTypes.DEFAULT_TYPE, prompt: str):
    chat_history = context.user_data.get('chat_history', [])
    target = get_message_target(update)

    try:
        model = genai.GenerativeModel(
            "gemini-1.5-flash",
            system_instruction=ACADEMIC_SYSTEM_INSTRUCTION
        )
        chat_session = model.start_chat(history=chat_history)

        # Run Gemini request in thread (non-blocking)
        response = await asyncio.to_thread(chat_session.send_message, prompt)

        # Safe extraction of text
        answer = getattr(response, "text", None)
        if not answer and hasattr(response, "candidates") and response.candidates:
            answer = response.candidates[0].content.parts[0].text
        if not answer:
            answer = "[Error] No text returned from Gemini."

        # Update chat history
        chat_history.append({'role': 'user', 'parts': [prompt]})
        chat_history.append({'role': 'model', 'parts': [answer]})
        context.user_data['chat_history'] = chat_history

        # Send answer in chunks
        limit = 4096
        for i in range(0, len(answer), limit):
            if target:
                await target.reply_text(answer[i:i + limit])

    except Exception as e:
        logger.error(f"Error in send_to_gemini: {e}")
        if target:
            await target.reply_text(f"[Error] A problem occurred while communicating with the AI: {e}")


# --- Clear History ---
async def clear_history(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.clear()
    await update.message.reply_text("✅ Conversation history has been cleared.")


# --- Cancel ---
async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    target = get_message_target(update)
    if target:
        await target.reply_text("Operation canceled.")
    return ConversationHandler.END


# --- Main ---
def main() -> None:
    persistence = PicklePersistence(filepath="bot_persistence.pkl")
    app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).persistence(persistence).build()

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

    app.add_handler(conv_handler)
    app.add_handler(CommandHandler("clear", clear_history))

    logger.info("Bot is running as a Specialist Academic Assistant...")
    app.run_polling()


if __name__ == "__main__":
    main()