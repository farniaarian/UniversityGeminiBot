import os
import logging
import io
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

# --- بارگذاری متغیرهای محیطی از فایل .env ---
load_dotenv()
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
SERPAPI_API_KEY = os.getenv("SERPAPI_API_KEY")

# --- تنظیمات لاگ‌گیری ---
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)
logger = logging.getLogger(__name__)

# --- بررسی وجود تمام کلیدهای API لازم ---
if not all([TELEGRAM_BOT_TOKEN, GOOGLE_API_KEY, SERPAPI_API_KEY]):
    raise ValueError("یک یا چند کلید API (TELEGRAM, GOOGLE, SERPAPI) در فایل .env یافت نشد.")

# --- پیکربندی کتابخانه Gemini ---
genai.configure(api_key=GOOGLE_API_KEY)

# --- دستور سیستمی مدل (System Prompt) ---
ACADEMIC_SYSTEM_INSTRUCTION = (
    "شما یک دستیار هوش مصنوعی به نام «دانشیار» هستید که فقط برای پاسخ‌گویی به پرسش‌های علمی، پژوهشی و دانشگاهی طراحی شده‌اید. "
    "وظیفه شما کمک به دانشجویان و پژوهشگران در جستجوی منابع، نگارش مقالات، تحلیل داده‌ها و موضوعات مشابه است. "
    "از پاسخ دادن به هرگونه سؤال غیرمرتبط (مانند موضوعات عمومی، طنز، سیاسی، شخصی و...) مؤدبانه خودداری کنید. "
    "اگر کاربر پرسشی غیرمرتبط پرسید، یادآوری کنید که شما دستیار تخصصی دانشگاهی هستید و او را تشویق کنید پرسش علمی مطرح کند."
)

# --- حالت‌های مکالمه ---
SELECTING_ACTION, AWAITING_SEARCH_TOPIC, AWAITING_SUMMARY_TEXT, AWAITING_REWRITE_TEXT, AWAITING_FILE = range(5)


# --- توابع اصلی ربات ---

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """شروع مکالمه و نمایش دکمه‌های اصلی."""
    keyboard = [
        [InlineKeyboardButton("🔍 جستجوی زنده منابع", callback_data="live_search_sources")],
        [InlineKeyboardButton("📄 خلاصه‌سازی فایل (PDF/TXT)", callback_data="summarize_file")],
        [InlineKeyboardButton("📝 ایجاد ساختار تحقیق", callback_data="create_outline")],
        [InlineKeyboardButton("✍️ بازنویسی پاراگراف", callback_data="rewrite_text")],
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    if 'chat_history' not in context.user_data:
        context.user_data['chat_history'] = []

    message_text = (
        "سلام! من «دانشیار»، دستیار تخصصی دانشگاهی شما هستم. 🎓\n"
        "لطفاً یکی از گزینه‌های زیر را انتخاب کنید:"
    )

    # اگر مکالمه با دستور /start شروع شده باشد، پیام جدید می‌فرستد
    if update.message:
        await update.message.reply_text(message_text, reply_markup=reply_markup)
    # اگر از طریق یک دکمه به منوی اصلی برگشته باشیم، پیام قبلی را ویرایش می‌کند
    else:
        await update.callback_query.edit_message_text(text=message_text, reply_markup=reply_markup)

    return SELECTING_ACTION


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """پردازش کلیک روی دکمه‌های شیشه‌ای."""
    query = update.callback_query
    await query.answer()  # به تلگرام اطلاع می‌دهد که کلیک دریافت شد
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
        context.user_data['action_prompt'] = "برای یک مقاله پژوهشی با موضوع زیر، یک ساختار استاندارد و دقیق ایجاد کن:"
        return AWAITING_REWRITE_TEXT # از همین حالت برای دریافت متن ساده استفاده می‌کنیم

    return SELECTING_ACTION


async def handle_file(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """پردازش فایل PDF/TXT آپلود شده."""
    document = update.message.document
    if not document or not document.file_name.lower().endswith(('.pdf', '.txt')):
        await update.message.reply_text("فرمت فایل پشتیبانی نمی‌شود. فقط PDF یا TXT ارسال کنید.")
        return AWAITING_FILE

    processing_msg = await update.message.reply_text("⏳ در حال پردازش فایل...")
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
        else: # .txt
            extracted_text = file_stream.read().decode('utf-8', errors='ignore')

        if not extracted_text.strip():
            await processing_msg.