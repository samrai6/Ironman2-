import html
import logging
import re

from pyrogram import Client
from pyrogram.enums import ParseMode
from pyrogram.types import (
    InlineQueryResultArticle,
    InlineQueryResultCachedDocument,
    InputTextMessageContent,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)

from database.ia_filterdb import get_search_results
from database.users_chats_db import db
from info import ADMINS, IS_VERIFY, CUSTOM_FILE_CAPTION
from utils import get_size, temp


LOGGER = logging.getLogger(__name__)


LANGUAGES = (
    "Kannada", "Hindi", "English", "Tamil", "Telugu", "Malayalam",
    "Bengali", "Marathi", "Punjabi", "Gujarati", "Urdu", "Japanese",
    "Korean", "Chinese", "Arabic", "Spanish", "French", "German",
)


def _language(filename):
    name = re.sub(r"[._+\\-]+", " ", filename or "")
    found = [lang for lang in LANGUAGES if re.search(rf"\b{re.escape(lang)}\b", name, re.I)]
    return " + ".join(found) if found else "Not specified"


@Client.on_inline_query()
async def inline_media_search(client, query):
    search = (query.query or "").strip()
    if len(search) < 2:
        return await query.answer([], cache_time=2)

    user_id = query.from_user.id
    LOGGER.info("Inline search request received (query length: %s, user: %s)", len(search), user_id)

    try:
        is_owner = user_id in ADMINS
        is_premium = await db.has_premium_access(user_id)
        is_verified = False
        if not is_owner and not is_premium and IS_VERIFY:
            is_verified = await db.is_user_verified(user_id)

        # Owner and premium users always get direct inline files.
        # Free users get direct files only while their verification is valid.
        direct_access = is_owner or is_premium or not IS_VERIFY or is_verified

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
            description = f"{size} • {language}"
            # Match the same custom caption used by the normal PM file sender.
            if CUSTOM_FILE_CAPTION:
                file_caption = CUSTOM_FILE_CAPTION.format(
                    file_name=filename,
                    file_size=size,
                    file_caption=getattr(file, "caption", None) or "",
                )
            else:
                file_caption = filename

            if direct_access:
                results.append(
                    InlineQueryResultCachedDocument(
                        id=f"{index}_{file.file_id}"[:64],
                        title=filename[:255],
                        document_file_id=file.file_id,
                        description=description[:255],
                        caption=file_caption,
                        parse_mode=ParseMode.HTML,
                    )
                )
            else:
                deep_link = f"https://t.me/{temp.U_NAME}?start=file_0_{file.file_id}"
                message_text = (
                    f"<b>{safe_filename}</b>\n\n"
                    f"💾 Size: <code>{size}</code>\n"
                    f"🌐 Language: <code>{language}</code>\n\n"
                    "Complete verification to get this file."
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

        LOGGER.info(
            "Inline search completed: %s result(s), direct_access=%s, owner=%s, premium=%s, verified=%s",
            len(results), direct_access, is_owner, is_premium, is_verified,
        )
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
