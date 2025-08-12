# -*- coding: utf-8 -*-

import os
import sys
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

# ---------------------------
# Ensure UTF-8 I/O for Persian text
# ---------------------------
# Make stdout/stderr UTF-8 so Persian logs and prints render correctly.
try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

# ---------------------------
# Environment and configuration
# ---------------------------

load_dotenv()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
SERPAPI_API_KEY = os.getenv("SERPAPI_API_KEY")

# Configure logging with explicit UTF-8 stream handler
_root_logger = logging.getLogger()
_root_logger.handlers.clear()
_stream_handler = logging.StreamHandler(sys.stdout)
_stream_handler.setFormatter(logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s"))
_stream_handler.setLevel(logging.INFO)
_root_logger.addHandler(_stream_handler)
_root_logger.setLevel(logging.INFO)
logger = logging.getLogger(__name__)

if not all([TELEGRAM_BOT_TOKEN, GOOGLE_API_KEY, SERPAPI_API_KEY]):
    missing = [
        name
        for name, val in [
            ("TELEGRAM_BOT_TOKEN", TELEGRAM_BOT_TOKEN),
            ("GOOGLE_API_KEY", GOOGLE_API_KEY),
            ("SERPAPI_API_KEY", SERPAPI_API_KEY),
        ]
        if not val
    ]
    raise ValueError(
        f"یک یا چند کلید API یافت نشد: {', '.join(missing)}. لطفاً فایل .env را بررسی کنید."
    )

# Configure Gemini
genai.configure(api_key=GOOGLE_API_KEY)

ACADEMIC_SYSTEM_INSTRUCTION = (
    "شما یک دستیار هوش مصنوعی به نام «دانشیار» هستید که فقط برای پاسخ‌گویی به پرسش‌های علمی، پژوهشی و دانشگاهی طراحی شده‌اید. "
    "وظیفه شما کمک به دانشجویان و پژوهشگران در جستجوی منابع، نگارش مقالات، تحلیل داده‌ها و موضوعات مشابه است. "
    "از پاسخ دادن به هرگونه سؤال غیرمرتبط (مانند موضوعات عمومی، طنز، سیاسی، شخصی و...) مؤدبانه خودداری کنید. "
    "اگر کاربر پرسشی غیرمرتبط پرسید، یادآوری کنید که شما دستیار تخصصی دانشگاهی هستید و او را تشویق کنید پرسش علمی مطرح کند."
)

SELECTING_ACTION, AWAITING_SEARCH_TOPIC, AWAITING_SUMMARY_TEXT, AWAITING_REWRITE_TEXT, AWAITING_FILE = range(5)

# ---------------------------
# Helper utilities
# ---------------------------

MAX_TELEGRAM_MSG = 4096
MAX_HISTORY_TURNS = 8  # number of user/model pairs to keep
MODEL_NAME = "gemini-1.5-flash"


def chunk_text(text: str, limit: int = MAX_TELEGRAM_MSG):
    for i in range(0, len(text), limit):
        yield text[i : i + limit]


def truncate_history(history: list, max_turns: int = MAX_HISTORY_TURNS):
    # history is a flat list of dicts: [user, model, user, model, ...]
    # keep last 2*max_turns entries
    if len(history) > 2 * max_turns:
        return history[-2 * max_turns :]
    return history


def get_model(context: ContextTypes.DEFAULT_TYPE):
    app_data = context.application.bot_data
    if "gemini_model" not in app_data:
        app_data["gemini_model"] = genai.GenerativeModel(
            MODEL_NAME, system_instruction=ACADEMIC_SYSTEM_INSTRUCTION
        )
    return app_data["gemini_model"]


# ---------------------------
# Handlers
# ---------------------------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    keyboard = [
        [InlineKeyboardButton("🔍 جستجوی زنده منابع", callback_data="live_search_sources")],
        [InlineKeyboardButton("📄 خلاصه‌سازی فایل (PDF/TXT)", callback_data="summarize_file")],
        [InlineKeyboardButton("📝 ایجاد ساختار تحقیق", callback_data="create_outline")],
        [InlineKeyboardButton("✍️ بازنویسی پاراگراف", callback_data="rewrite_text")],
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    if "chat_history" not in context.user_data:
        context.user_data["chat_history"] = []

    message_text = (
        "سلام! من «دانشیار»، دستیار تخصصی دانشگاهی شما هستم. 🎓\n"
        "لطفاً یکی از گزینه‌های زیر را انتخاب کنید:"
    )

    if update.message:
        await update.message.reply_text(message_text, reply_markup=reply_markup)
    else:
        await update.callback_query.edit_message_text(text=message_text, reply_markup=reply_markup)

    return SELECTING_ACTION


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    txt = (
        "راهنما:\n"
        "- /start برای شروع و نمایش منو\n"
        "- /clear پاک کردن تاریخچه مکالمه\n"
        "- /help نمایش این راهنما\n\n"
        "ویژگی‌ها:\n"
        "• جستجوی زنده منابع از گوگل اسکولار و جمع‌بندی علمی\n"
        "• خلاصه‌سازی فایل‌های PDF/TXT\n"
        "• ایجاد ساختار تحقیق\n"
        "• بازنویسی پاراگراف‌ها به لحن علمی\n"
    )
    await update.message.reply_text(txt)


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    action = query.data

    if action == "live_search_sources":
        await query.edit_message_text(text="لطفاً موضوع مورد نظر برای جستجو را وارد کنید:")
        return AWAITING_SEARCH_TOPIC
    elif action == "summarize_file":
        await query.edit_message_text(text="لطفاً فایل PDF یا TXT خود را ارسال کنید.")
        return AWAITING_FILE
    elif action == "rewrite_text":
        await query.edit_message_text(text="لطفاً پاراگرافی که باید بازنویسی شود را ارسال کنید:")
        return AWAITING_REWRITE_TEXT
    elif action == "create_outline":
        await query.edit_message_text(text="موضوع تحقیق خود را برای ایجاد ساختار ارسال کنید:")
        context.user_data["action_prompt"] = (
            "برای یک مقاله پژوهشی با موضوع زیر، یک ساختار استاندارد و دقیق ایجاد کن. "
            "بخش‌ها را شامل: چکیده، مقدمه، کارهای مرتبط، روش‌شناسی، آزمایش‌ها/داده‌ها، نتایج، بحث، محدودیت‌ها، کارهای آینده و منابع قرار بده. "
            "برای هر بخش ۱-۲ جمله توضیح کوتاه اضافه کن."
        )
        return AWAITING_REWRITE_TEXT

    return SELECTING_ACTION


async def handle_file(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    document = update.message.document
    if not document or not document.file_name.lower().endswith((".pdf", ".txt")):
        await update.message.reply_text("فرمت فایل پشتیبانی نمی‌شود. فقط PDF یا TXT ارسال کنید.")
        return AWAITING_FILE

    # Size guard (20 MB)
    if document.file_size and document.file_size > 20 * 1024 * 1024:
        await update.message.reply_text("حجم فایل خیلی بزرگ است (بیش از 20MB). لطفاً فایل کوچک‌تری ارسال کنید.")
        return ConversationHandler.END

    processing_msg = await update.message.reply_text("⏳ در حال پردازش فایل...")
    try:
        file = await document.get_file()
        file_content_bytes = await file.download_as_bytearray()
        file_stream = io.BytesIO(file_content_bytes)

        async def extract_pdf_text(stream: io.BytesIO) -> str:
            reader = PdfReader(stream)
            parts = []
            for page in reader.pages:
                text = page.extract_text() or ""
                parts.append(text)
            return "\n".join(parts)

        if document.file_name.lower().endswith(".pdf"):
            extracted_text = await asyncio.to_thread(extract_pdf_text, file_stream)
        else:
            extracted_text = file_stream.read().decode("utf-8", errors="ignore")

        if not extracted_text.strip():
            await processing_msg.edit_text("متنی در فایل یافت نشد یا فایل قابل خواندن نیست.")
            return ConversationHandler.END

        await processing_msg.edit_text("✅ فایل پردازش شد. در حال خلاصه‌سازی...")
        prompt = (
            "لطفاً متن زیر را خلاصه کرده و خروجی را در قالب زیر ارائه بده:\n"
            "1) چکیده (۱۵۰ تا ۲۰۰ کلمه)\n"
            "2) نکات کلیدی به‌صورت بولت‌پوینت\n"
            "3) محدودیت‌های ذکرشده یا قابل برداشت\n"
            "4) مسیرهای پژوهشی آتی\n"
            "زبان پاسخ را مطابق زبان متن نگه‌دار.\n\n---\n"
            f"{extracted_text[:20000]}\n---"
        )
        await send_to_gemini(update, context, prompt)

    except Exception as e:
        logger.exception("Error handling file")
        await processing_msg.edit_text("خطایی در پردازش فایل رخ داد. لطفاً دوباره تلاش کنید.")

    await update.message.reply_text("برای شروع دوباره /start را بزنید.")
    return ConversationHandler.END


async def handle_live_search(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user_topic = update.message.text
    await update.message.reply_text(f"⏳ در حال جستجو در گوگل اسکولار برای: «{user_topic}» ...")
    try:
        params = {
            "engine": "google_scholar",
            "q": user_topic,
            "api_key": SERPAPI_API_KEY,
        }
        results = await asyncio.to_thread(lambda: GoogleSearch(params).get_dict())
        organic_results = results.get("organic_results", [])

        if not organic_results:
            await update.message.reply_text("نتیجه‌ای یافت نشد. موضوع دیگری را امتحان کنید.")
            return ConversationHandler.END

        search_summary = ""
        for i, result in enumerate(organic_results[:5]):  # limit to top 5
            title = result.get("title", "بدون عنوان")
            link = result.get("link", "بدون لینک")
            snippet = result.get("snippet", "بدون خلاصه")
            pub_info = result.get("publication_info", {}).get("summary", "")
            if pub_info:
                snippet = f"{snippet} — {pub_info}"
            search_summary += f"منبع {i+1}:\nعنوان: {title}\nخلاصه: {snippet}\nلینک: {link}\n\n"

        prompt = (
            f"بر اساس نتایج جستجوی زنده زیر از گوگل اسکولار درباره «{user_topic}»، یک جمع‌بندی علمی و دقیق ارائه بده. "
            "کارهای کلیدی را از نظر نوآوری، روش‌شناسی، داده/دامنه، و نتایج مقایسه کن. "
            "شکاف‌ها و مسیرهای پژوهشی آتی را مشخص کن و در پایان فهرست منابع پیشنهادی کوتاه (نویسنده/سال/کلیدواژه) بده.\n\n"
            "--- نتایج جستجو ---\n"
            f"{search_summary}\n"
            "--- پایان نتایج ---"
        )
        await update.message.reply_text("✅ نتایج یافت شد. در حال تحلیل...")
        await send_to_gemini(update, context, prompt)

    except Exception as e:
        logger.exception("Error in live search")
        await update.message.reply_text("خطایی در جستجو رخ داد. لطفاً بعداً دوباره امتحان کنید.")

    await update.message.reply_text("برای شروع دوباره /start را بزنید.")
    return ConversationHandler.END


async def handle_simple_prompt(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user_text = update.message.text
    base_prompt = context.user_data.pop("action_prompt", user_text)

    if base_prompt != user_text:
        full_prompt = f"{base_prompt}\n\n{user_text}"
    else:
        full_prompt = user_text

    await update.message.reply_text("⏳ در حال پردازش...")
    await send_to_gemini(update, context, full_prompt)

    await update.message.reply_text("برای شروع دوباره /start را بزنید.")
    return ConversationHandler.END


async def send_to_gemini(update: Update, context: ContextTypes.DEFAULT_TYPE, prompt: str):
    chat_history = context.user_data.get("chat_history", [])
    chat_history = truncate_history(chat_history)
    context.user_data["chat_history"] = chat_history

    try:
        model = get_model(context)

        def _call_llm():
            chat_session = model.start_chat(history=chat_history)
            resp = chat_session.send_message(prompt)
            return resp.text.strip() if hasattr(resp, "text") and resp.text else ""

        answer = await asyncio.to_thread(_call_llm)

        # Update history
        chat_history.append({"role": "user", "parts": [prompt]})
        chat_history.append({"role": "model", "parts": [answer]})
        context.user_data["chat_history"] = truncate_history(chat_history)

        if not answer:
            await update.message.reply_text("پاسخی دریافت نشد. لطفاً دوباره تلاش کنید.")
            return

        for chunk in chunk_text(answer):
            await update.message.reply_text(chunk)

    except Exception as e:
        logger.exception("Error in send_to_gemini")
        await update.message.reply_text("مشکلی در ارتباط با موتور هوش مصنوعی رخ داد. لطفاً بعداً دوباره تلاش کنید.")


async def clear_history(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    context.user_data.clear()
    await update.message.reply_text("✅ تاریخچه مکالمه پاک شد.")


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if update.callback_query:
        await update.callback_query.edit_message_text("عملیات لغو شد.")
    else:
        await update.message.reply_text("عملیات لغو شد.")
    return ConversationHandler.END


# ---------------------------
# Entrypoint
# ---------------------------

def main() -> None:
    persistence = PicklePersistence(filepath="bot_persistence.pkl")
    app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).persistence(persistence).build()

    general_handler = MessageHandler(filters.TEXT & ~filters.COMMAND, handle_simple_prompt)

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
        name="main_conversation_handler",
    )

    app.add_handler(conv_handler)
    app.add_handler(CommandHandler("clear", clear_history))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(general_handler)

    print("Bot is running as a Specialist Academic Assistant...")
    app.run_polling()


if __name__ == "__main__":
    main()