import os
import json
import time
import logging
import requests
import tempfile
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, MessageHandler, CallbackQueryHandler,
    ConversationHandler, filters, ContextTypes, CommandHandler
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ── Конфиг ───────────────────────────────────────────────────────────────────
TELEGRAM_TOKEN    = os.environ["THOUGHTS_BOT_TOKEN"]
ANTHROPIC_API_KEY = os.environ["ANTHROPIC_API_KEY"]
WEBHOOK_URL       = os.environ["APPS_SCRIPT_URL"]
WEBHOOK_SECRET    = os.environ["APPS_SCRIPT_SECRET"]
ALLOWED_USER_ID   = int(os.environ.get("ALLOWED_USER_ID", "0"))

DOC_ID  = "1TMIxc2yYJK1gSdAUd-jvd8vbkBiVm6CsrPrZQfYskwc"
TAB_ID  = "t.1hbei9eqbmhg"  # Thoughts and quotations

# ── Состояния диалога ────────────────────────────────────────────────────────
ASK_TYPE, ASK_SECTION = range(2)

# ── Webhook ───────────────────────────────────────────────────────────────────
def call_webhook(action: str, params: dict) -> dict:
    resp = requests.post(
        WEBHOOK_URL,
        json={"secret": WEBHOOK_SECRET, "action": action, "params": params},
        timeout=30
    )
    resp.raise_for_status()
    return resp.json()

# ── Claude API ────────────────────────────────────────────────────────────────
def ask_claude(messages: list, system: str = "") -> str:
    for attempt in range(3):
        try:
            resp = requests.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": ANTHROPIC_API_KEY,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json"
                },
                json={
                    "model": "claude-sonnet-4-20250514",
                    "max_tokens": 1000,
                    "system": system,
                    "messages": messages
                },
                timeout=45
            )
            resp.raise_for_status()
            data = resp.json()
            return "".join(b["text"] for b in data["content"] if b["type"] == "text")
        except requests.exceptions.HTTPError as e:
            if e.response.status_code == 429 and attempt < 2:
                time.sleep(10 * (attempt + 1))
            else:
                raise

# ── Извлечь текст из изображения ──────────────────────────────────────────────
def extract_text_from_image(image_bytes: bytes) -> str:
    import base64
    b64 = base64.standard_b64encode(image_bytes).decode("utf-8")
    return ask_claude(
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}},
                {"type": "text", "text": "Extract all text from this image. Return only the extracted text, nothing else."}
            ]
        }]
    )

# ── Транскрибировать аудио ────────────────────────────────────────────────────
def transcribe_audio(audio_bytes: bytes) -> str:
    """Транскрибирует аудио через OpenAI Whisper API"""
    openai_key = os.environ.get("OPENAI_API_KEY", "")
    if not openai_key:
        return "[Audio transcription unavailable — add OPENAI_API_KEY]"

    with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as f:
        f.write(audio_bytes)
        tmp_path = f.name

    with open(tmp_path, "rb") as f:
        resp = requests.post(
            "https://api.openai.com/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {openai_key}"},
            files={"file": ("audio.ogg", f, "audio/ogg")},
            data={"model": "whisper-1"},
            timeout=60
        )
    os.unlink(tmp_path)
    resp.raise_for_status()
    return resp.json().get("text", "")

# ── Форматировать запись через Claude ─────────────────────────────────────────
def format_entry(raw_text: str, entry_type: str) -> str:
    system = """You are an academic assistant helping format research notes for a Master's thesis 
on conflict studies, peacebuilding and security (University of Edinburgh).
Format the given text into a clean, academic English note.
- If it's a QUOTE: keep the original wording, clean up formatting, add [QUOTE] label
- If it's OWN THOUGHT: rephrase into clear academic English, add [MY THOUGHT] label
Return only the formatted text, nothing else."""

    result = ask_claude(
        system=system,
        messages=[{
            "role": "user",
            "content": f"Type: {entry_type}\n\nText: {raw_text}"
        }]
    )
    return result.strip()

# ── Получить разделы вкладки ──────────────────────────────────────────────────
def get_sections() -> list:
    result = call_webhook("readTab", {"docId": DOC_ID, "tabId": TAB_ID})
    sections = result.get("result", {}).get("sections", [])
    return [s["title"] for s in sections if s["title"].strip()]

# ── Хэндлеры ─────────────────────────────────────────────────────────────────

async def handle_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Принимает текст, фото или аудио"""
    user = update.effective_user
    if ALLOWED_USER_ID and user.id != ALLOWED_USER_ID:
        await update.message.reply_text("⛔ Нет доступа")
        return ConversationHandler.END

    raw_text = ""

    # Фото
    if update.message.photo:
        await update.message.reply_text("📷 Читаю текст с фото...")
        photo = update.message.photo[-1]
        file = await context.bot.get_file(photo.file_id)
        image_bytes = await file.download_as_bytearray()
        raw_text = extract_text_from_image(bytes(image_bytes))
        if update.message.caption:
            raw_text = update.message.caption + "\n\n" + raw_text

    # Аудио / голосовое
    elif update.message.voice or update.message.audio:
        await update.message.reply_text("🎙 Транскрибирую аудио...")
        voice = update.message.voice or update.message.audio
        file = await context.bot.get_file(voice.file_id)
        audio_bytes = await file.download_as_bytearray()
        raw_text = transcribe_audio(bytes(audio_bytes))

    # Текст
    elif update.message.text:
        raw_text = update.message.text

    if not raw_text.strip():
        await update.message.reply_text("❌ Не удалось извлечь текст. Попробуй ещё раз.")
        return ConversationHandler.END

    context.user_data["raw_text"] = raw_text
    await update.message.reply_text(f"📝 Получил:\n\n{raw_text[:500]}")

    # Спрашиваем тип
    keyboard = [[
        InlineKeyboardButton("💬 Цитата", callback_data="quote"),
        InlineKeyboardButton("💡 Моя мысль", callback_data="thought")
    ]]
    await update.message.reply_text(
        "Это цитата или твоя мысль?",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )
    return ASK_TYPE


async def handle_type(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обрабатывает выбор типа, показывает разделы"""
    query = update.callback_query
    await query.answer()

    entry_type = "QUOTE" if query.data == "quote" else "OWN THOUGHT"
    context.user_data["entry_type"] = entry_type

    await query.edit_message_text(f"{'💬 Цитата' if entry_type == 'QUOTE' else '💡 Моя мысль'} — понял.")
    await query.message.reply_text("📂 Смотрю структуру документа...")

    try:
        sections = get_sections()
    except Exception as e:
        await query.message.reply_text(f"❌ Ошибка чтения разделов: {e}")
        return ConversationHandler.END

    if not sections:
        await query.message.reply_text("❌ Разделы не найдены в вкладке Thoughts and quotations.")
        return ConversationHandler.END

    context.user_data["sections"] = sections

    keyboard = [[InlineKeyboardButton(s, callback_data=f"sec_{i}")] for i, s in enumerate(sections)]
    await query.message.reply_text(
        "В какой раздел добавить?",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )
    return ASK_SECTION


async def handle_section(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Форматирует и записывает в документ"""
    query = update.callback_query
    await query.answer()

    idx = int(query.data.replace("sec_", ""))
    section = context.user_data["sections"][idx]
    raw_text = context.user_data["raw_text"]
    entry_type = context.user_data["entry_type"]

    await query.edit_message_text(f"📌 Раздел: {section}")
    await query.message.reply_text("✍️ Форматирую через Claude...")

    try:
        formatted = format_entry(raw_text, entry_type)
    except Exception as e:
        await query.message.reply_text(f"❌ Ошибка Claude: {e}")
        return ConversationHandler.END

    await query.message.reply_text(f"Будет добавлено:\n\n{formatted}")

    try:
        call_webhook("appendToSection", {
            "docId": DOC_ID,
            "tabId": TAB_ID,
            "sectionTitle": section,
            "text": formatted
        })
        await query.message.reply_text(f"✅ Добавлено в раздел «{section}»")
    except Exception as e:
        await query.message.reply_text(f"❌ Ошибка записи: {e}")

    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Отменено.")
    return ConversationHandler.END


# ── Запуск ────────────────────────────────────────────────────────────────────
def main():
    app = Application.builder().token(TELEGRAM_TOKEN).build()

    conv = ConversationHandler(
        entry_points=[
            MessageHandler(filters.TEXT | filters.PHOTO | filters.VOICE | filters.AUDIO, handle_input)
        ],
        states={
            ASK_TYPE:    [CallbackQueryHandler(handle_type, pattern="^(quote|thought)$")],
            ASK_SECTION: [CallbackQueryHandler(handle_section, pattern="^sec_")],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        per_user=True
    )

    app.add_handler(conv)
    logger.info("Thoughts bot started")
    app.run_polling()


if __name__ == "__main__":
    main()
