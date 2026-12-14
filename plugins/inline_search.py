import html
import logging
import re

from pyrogram import Client
from pyrogram.enums import ParseMode
from pyrogram.types import (
    InlineQueryResultArticle,
    InputTextMessageContent,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)

from database.ia_filterdb import get_search_results
from utils import get_size, temp


LOGGER = logging.getLogger(__name__)


LANGUAGES = (
    "Kannada", "Hindi", "English", "Tamil", "Telugu", "Malayalam",
    "Bengali", "Marathi", "Punjabi", "Gujarati", "Urdu", "Japanese",
    "Korean", "Chinese", "Arabic", "Spanish", "French", "German",
)


def _language(filename):
    name = re.sub(r"[._+\-]+", " ", filename or "")
    found = [lang for lang in LANGUAGES if re.search(rf"\b{re.escape(lang)}\b", name, re.I)]
    return " + ".join(found) if found else "Not specified"


@Client.on_inline_query()
async def inline_media_search(client, query):
    search = (query.query or "").strip()
    if len(search) < 2:
        return await query.answer([], cache_time=2)

    LOGGER.info("Inline search request received (query length: %s)", len(search))
    try:
        files, _, _ = await get_search_results(
            chat_id=None,
            query=search,
            max_results=20,
            offset=0,
        )
        results = []
        for index, file in enumerate(files):
            filename = file.file_name or "File"
            safe_filename = html.escape(filename)
            size = get_size(file.file_size)
            language = _language(filename)
            deep_link = f"https://t.me/{temp.U_NAME}?start=file_0_{file.file_id}"
            description = f"{size} • {language}"
            message_text = (
                f"<b>{filename}</b>\n\n"
                f"💾 Size: <code>{size}</code>\n"
                f"🌐 Language: <code>{language}</code>\n\n"
                "Tap below to get this file."
            )
            results.append(
                InlineQueryResultArticle(
                    id=f"{index}_{file.file_id}"[:64],
                    title=filename[:255],
                    description=description[:255],
                    input_message_content=InputTextMessageContent(
                        message_text,
                        parse_mode=ParseMode.HTML,
                        disable_web_page_preview=True,
                    ),
                    reply_markup=InlineKeyboardMarkup(
                        [[InlineKeyboardButton("📥 Get File", url=deep_link)]]
                    ),
                )
            )

        LOGGER.info("Inline search completed: %s result(s)", len(results))
        await query.answer(
            results,
            cache_time=0,
            is_personal=True,
            switch_pm_text="Open bot",
            switch_pm_parameter="start",
        )
    except Exception:
        LOGGER.exception("Inline search failed")
        await query.answer([], cache_time=0, is_personal=True)
