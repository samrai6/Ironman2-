import re
import logging
import asyncio
from datetime import datetime
from collections import defaultdict
from plugins.Dreamxfutures.Imdbposter import get_movie_detailsx, fetch_image, get_movie_details
from database.users_chats_db import db
from pyrogram import Client, filters, enums
from info import CHANNELS, MOVIE_UPDATE_CHANNEL, KANNADA_MOVIE_UPDATE_CHANNEL, LINK_PREVIEW, ABOVE_PREVIEW, BAD_WORDS, LANDSCAPE_POSTER, TMDB_POSTER
from Script import script
from database.ia_filterdb import save_file
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from utils import temp
from pymongo.errors import PyMongoError, DuplicateKeyError
from pyrogram.errors import MessageIdInvalid, MessageNotModified, FloodWait
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

# Precomputed sets for faster lookups
IGNORE_WORDS = {
    "rarbg", "dub", "sub", "sample", "mkv", "aac", "combined", "kiccha1",
    "action", "adventure", "animation", "biography", "comedy", "crime", 
    "documentary", "drama", "fantasy", "film-noir", "history", 
    "horror", "music", "musical", "mystery", "romance", "sci-fi", "sport", 
    "thriller", "war", "western", "hdcam", "hdtc", "camrip", "ts", "tc", 
    "telesync", "dvdscr", "dvdrip", "predvd", "webrip", "web-dl", "tvrip", 
    "hdtv", "web dl", "webdl", "bluray", "brrip", "bdrip", "360p", "480p", 
    "720p", "1080p", "2160p", "4k", "1440p", "540p", "240p", "140p", "hevc", 
    "hdrip", "hin", "hindi", "tam", "tamil", "kan", "kannada", "tel", "telugu", 
    "mal", "malayalam", "eng", "english", "pun", "punjabi", "ben", "bengali", 
    "mar", "marathi", "guj", "gujarati", "urd", "urdu", "kor", "korean", "jpn", 
    "japanese", "nf", "netflix", "sonyliv", "sony", "sliv", "amzn", "prime", 
    "primevideo", "hotstar", "zee5", "jio", "jhs", "aha", "hbo", "paramount", 
    "apple", "hoichoi", "sunnxt", "viki"
}|BAD_WORDS

# Constants
CAPTION_LANGUAGES = {
    "hin": "Hindi", "hindi": "Hindi",
    "tam": "Tamil", "tamil": "Tamil",
    "kan": "Kannada", "kannada": "Kannada",
    "tel": "Telugu", "telugu": "Telugu",
    "mal": "Malayalam", "malayalam": "Malayalam",
    "eng": "English", "english": "English",
    "pun": "Punjabi", "punjabi": "Punjabi",
    "ben": "Bengali", "bengali": "Bengali",
    "mar": "Marathi", "marathi": "Marathi",
    "guj": "Gujarati", "gujarati": "Gujarati",
    "urd": "Urdu", "urdu": "Urdu",
    "kor": "Korean", "korean": "Korean",
    "jpn": "Japanese", "japanese": "Japanese",
}

OTT_PLATFORMS = {
    "nf": "Netflix", "netflix": "Netflix",
    "sonyliv": "SonyLiv", "sony": "SonyLiv", "sliv": "SonyLiv",
    "amzn": "Amazon Prime Video", "prime": "Amazon Prime Video", "primevideo": "Amazon Prime Video",
    "hotstar": "Disney+ Hotstar", "zee5": "Zee5",
    "jio": "JioHotstar", "jhs": "JioHotstar",
    "aha": "Aha", "hbo": "HBO Max", "paramount": "Paramount+",
    "apple": "Apple TV+", "hoichoi": "Hoichoi", "sunnxt": "Sun NXT", "viki": "Viki"
}

STANDARD_GENRES = {
    'Action', 'Adventure', 'Animation', 'Biography', 'Comedy', 'Crime', 'Documentary',
    'Drama', 'Family', 'Fantasy', 'Film-Noir', 'History', 'Horror', 'Music',
    'Musical', 'Mystery', 'Romance', 'Sci-Fi', 'Sport', 'Thriller', 'War', 'Western'
}

# Precompiled regex patterns
CLEAN_PATTERN = re.compile(r'@(?!SKR_UPDATES(?=$|[^\w]))[^ \n\r\t\.,:;!?()\[\]{}<>\\/"\'=_%]+|\bwww\.[^\s\]\)]+|\([\@^]+\)|\[[\@^]+\]')
NORMALIZE_PATTERN = re.compile(r"[._]+|[()\[\]{}:;'–!,.?_]")
QUALITY_PATTERN = re.compile(
    r"\b(?:HDCam|HDTC|CamRip|TS|TC|TeleSync|DVDScr|DVDRip|PreDVD|"
    r"WEBRip|WEB-DL|TVRip|HDTV|WEB DL|WebDl|BluRay|BRRip|BDRip|"
    r"360p|480p|720p|1080p|2160p|4K|1440p|540p|240p|140p|HEVC|HDRip)\b", 
    re.IGNORECASE
)
YEAR_PATTERN = re.compile(r"(?<![A-Za-z0-9])(?:19|20)\d{2}(?![A-Za-z0-9])")
RANGE_REGEX = re.compile(r'\bS(\d{1,2})[^\w\n\r]*E(?:p(?:isode)?)?0*(\d{1,2})\s*(?:to|-)\s*(?:E(?:p(?:isode)?)?)?0*(\d{1,2})',re.IGNORECASE)
SINGLE_REGEX = re.compile(r'\bS(\d{1,2})[^\w\n\r]*E(?:p(?:isode)?)?0*(\d{1,3})', re.IGNORECASE)
NAMED_REGEX = re.compile(r'Season\s*0*(\d{1,2})[\s\-,:]*Ep(?:isode)?\s*0*(\d{1,3})', re.IGNORECASE)
EP_ONLY_RANGE = re.compile(r'\b(?:EP|Episode)0*(\d{1,3})\s*-\s*0*(\d{1,3})\b',re.IGNORECASE)


MEDIA_FILTER = filters.document | filters.video | filters.audio
locks = defaultdict(asyncio.Lock)
pending_updates = {}
# Independent state for the Kannada-only notification pipeline.
kannada_locks = defaultdict(asyncio.Lock)
kannada_pending_updates = {}
error_tmdb = False

def clean_mentions_links(text: str) -> str:
    return CLEAN_PATTERN.sub("", text or "").strip()

def normalize(s: str) -> str:
    s = NORMALIZE_PATTERN.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()

def remove_ignored_words(text: str) -> str:
    IGNORE_WORDS_LOWER = {w.lower() for w in IGNORE_WORDS}
    return " ".join(word for word in text.split() if word.lower() not in IGNORE_WORDS_LOWER)

RESOLUTION_PATTERN = re.compile(
    r"\b(?:140p|240p|360p|460p|480p|540p|720p|1080p|1440p|2160p|4K)\b",
    re.IGNORECASE
)
SOURCE_PATTERN = re.compile(
    r"\b(?:WEB[- ]?DL|WEBRip|BluRay|BRRip|BDRip|HDRip|HDCam|HDTC|"
    r"CamRip|TeleSync|DVDScr|DVDRip|PreDVD|TVRip|HDTV|HEVC|AVC|"
    r"x264|x265|H264|H265|AV1|TS|TC)\b",
    re.IGNORECASE
)
SOURCE_LABELS = {
    "web dl": "WEB-DL", "web-dl": "WEB-DL", "webdl": "WEB-DL",
    "webrip": "WEBRip", "bluray": "BluRay", "brrip": "BRRip",
    "bdrip": "BDRip", "hdrip": "HDRip", "hevc": "HEVC",
    "h264": "H264", "h265": "H265", "x264": "x264", "x265": "x265",
    "hdtv": "HDTV", "hdcam": "HDCam", "hdtc": "HDTC",
    "camrip": "CamRip", "telesync": "TeleSync", "dvdscr": "DVDScr",
    "dvdrip": "DVDRip", "predvd": "PreDVD", "tvrip": "TVRip",
    "avc": "AVC", "av1": "AV1", "ts": "TS", "tc": "TC"
}

def get_qualities(text: str) -> str:
    qualities = RESOLUTION_PATTERN.findall(text)
    unique = {quality.lower() for quality in qualities}
    def resolution_order(value):
        return 0 if value.lower() == "4k" else int(re.search(r"\d+", value).group())
    return " ".join(sorted(unique, key=resolution_order)) if unique else "N/A"

def get_sources(text: str) -> str:
    found = []
    for match in SOURCE_PATTERN.finditer(text or ""):
        key = re.sub(r"\s+", " ", match.group(0).lower())
        label = SOURCE_LABELS.get(key, match.group(0))
        if label not in found:
            found.append(label)
    return " ".join(found) if found else ""

def extract_ott_platform(text: str) -> str:
    text = text.lower()
    platforms = {plat for key, plat in OTT_PLATFORMS.items() if key in text}
    return " | ".join(platforms) if platforms else "N/A"

def extract_season_episode(filename: str) -> Tuple[Optional[int], Optional[str]]:
    if m := EP_ONLY_RANGE.search(filename):
        return 1, f"{int(m.group(1))}-{int(m.group(2))}"
    for pattern in (RANGE_REGEX, SINGLE_REGEX, NAMED_REGEX):
        if m := pattern.search(filename):
            season = int(m.group(1))
            if pattern == RANGE_REGEX:
                ep = f"{m.group(2)}-{m.group(3)}"
            else:
                ep = m.group(2)
            return season, ep
    return None, None

def schedule_update(bot, base_name, delay=5, collection=None, channel_id=None, pending=None):
    if collection is None:
        collection = db.movie_updates
    channel_id = MOVIE_UPDATE_CHANNEL if channel_id is None else channel_id
    pending = pending if pending is not None else pending_updates
    if handle := pending.get(base_name):
        if not handle.cancelled():
            handle.cancel()

    loop = asyncio.get_event_loop()
    pending[base_name] = loop.call_later(
        delay,
        lambda: asyncio.create_task(
            update_movie_message(bot, base_name, collection, channel_id)
        )
    )
def extract_media_info(filename: str, caption: str):
    filename = normalize(clean_mentions_links(filename).title())
    caption_clean = clean_mentions_links(caption).lower() if caption else ""
    unified = f"{caption_clean} {filename.lower()}".strip()

    season = episode = year = None
    tag = "#MOVIE"
    processed_raw = base_raw = filename
    quality = get_qualities(caption_clean) or get_qualities(filename.lower()) or "N/A"
    ott_platform = extract_ott_platform(f"{filename} {caption_clean}")

    lang_keys = {k for k in CAPTION_LANGUAGES if k in caption_clean or k in filename.lower()}
    language = ", ".join(sorted({CAPTION_LANGUAGES[k] for k in lang_keys})) if lang_keys else "N/A"

    season, episode = extract_season_episode(filename)
    if season is not None:
        tag = "#SERIES"
        if m := (RANGE_REGEX.search(filename) or SINGLE_REGEX.search(filename) or NAMED_REGEX.search(filename) or EP_ONLY_RANGE.search(filename)):
            match_str = m.group(0)
            start_idx = filename.lower().find(match_str.lower())
            end_idx = start_idx + len(match_str)
            processed_raw = filename[:end_idx]
            base_raw = filename[:start_idx]
            if year_match := YEAR_PATTERN.search(filename.lower()[end_idx:]):
                y = year_match.group(0)
                yi = filename.lower().find(y, end_idx)
                if yi != -1:
                    processed_raw = filename[:yi+4]
                    base_raw += f" {y}"
    else:
        if year_match := YEAR_PATTERN.search(unified):
            year = year_match.group(0)
            year_idx = filename.lower().find(year.lower())
            if year_idx != -1:
                processed_raw = filename[:year_idx + 4]
                base_raw = processed_raw
        else:
            if qual_match := QUALITY_PATTERN.search(unified):
                qual_str = qual_match.group(0)
                qual_idx = filename.lower().find(qual_str.lower())
                if qual_idx != -1:
                    processed_raw = filename[:qual_idx]
                    base_raw = processed_raw

    base_name = normalize(remove_ignored_words(normalize(base_raw)))
    if year and year not in base_name:
        base_name += f" {year}"

    if base_name.endswith(")"):
        base_name = re.sub(r"\s+\(\d{4}\)$", "", base_name)
        if year:
            base_name += f" {year}"

    # -------------------------
    # NEW: strip season/episode tokens from final base_name
    # -------------------------
    def _strip_season_episode_tokens(name: str) -> str:
        """
        Remove common season/episode markers from a title while preserving a trailing year.
        Examples removed: S01, s01e02, 1x02, season 1, ep 02, episode 2, part 1
        """
        if not name:
            return name

        # Preserve trailing year (e.g. "Title (2020)" or "Title 2020")
        year_match = re.search(r'\(?\b(19|20)\d{2}\b\)?\s*$', name)
        year_part = ""
        if year_match:
            year_part = year_match.group(0)
            name = name[:year_match.start()].strip()

        # Common patterns to remove
        patterns = [
            r'\bS\d{1,2}E\d{1,2}\b',     # S01E02
            r'\bS\d{1,2}\b',             # S01
            r'\bE\d{1,2}\b',             # E02
            r'\b\d{1,2}x\d{1,2}\b',      # 1x02
            r'\bSeason\s*\d{1,2}\b',     # Season 1
            r'\bEp(?:isode)?\.?\s*\d{1,3}\b',  # Ep02, Episode 2
            r'\bEpisode\s*\d{1,3}\b',
            r'\bPart\s*\d{1,2}\b'
        ]

        for p in patterns:
            name = re.sub(p, ' ', name, flags=re.IGNORECASE)

        # Remove leftover separators and extra whitespace
        name = re.sub(r'[_\.\-]+', ' ', name)     # underscores/dots/hyphens
        name = re.sub(r'\s+', ' ', name).strip()

        # Reattach year in canonical form if we removed it earlier
        if year_part:
            y = re.search(r'(19|20)\d{2}', year_part)
            if y:
                name = f"{name} {y.group(0)}"

        return name.strip()

    base_name = _strip_season_episode_tokens(base_name)
    # If stripping accidentally removed everything, fall back to a safer value
    if not base_name:
        base_name = normalize(remove_ignored_words(normalize(processed_raw))) or filename

    return {
        "processed": normalize(processed_raw),
        "base_name": base_name,
        "tag": tag,
        "season": season,
        "episode": episode,
        "year": year,
        "quality": quality,
        "ott_platform": ott_platform,
        "language": language
    }


def is_kannada_single_language(filename: str, caption: str) -> bool:
    """Accept Kannada-only releases; reject dual/multi-audio and other language tags in filename."""
    filename_text = (filename or "").lower()
    caption_text = (caption or "").lower()
    combined_text = f"{filename_text} {caption_text}"

    # Explicit dual/multi-audio labels anywhere always disqualify the file.
    if re.search(
        r"\b(?:dual\s*audio|multi[\s-]*(?:audio|language)|multi[- ]?lang)\b",
        combined_text,
        re.IGNORECASE
    ):
        return False

    # The release filename is the primary source for the audio-language tag.
    kannada_pattern = r"(?<![a-z])(?:kan|kannada)(?![a-z])"
    if not re.search(kannada_pattern, filename_text, re.IGNORECASE):
        return False

    # Reject another language only when it is tagged in the filename.
    # Captions often contain unrelated language names/metadata; treating every
    # language word in a caption as an audio track caused Kannada releases
    # such as "Love Today (2022) Kannada ..." to be incorrectly rejected.
    other_language_pattern = (
        r"(?<![a-z])(?:hin|hindi|tam|tamil|tel|telugu|mal|malayalam|eng|english|"
        r"pun|punjabi|ben|bengali|mar|marathi|guj|gujarati|urd|urdu|kor|korean|jpn|japanese)(?![a-z])"
    )
    return not re.search(other_language_pattern, filename_text, re.IGNORECASE)


@Client.on_message(filters.chat(CHANNELS) & MEDIA_FILTER)
async def media_handler(bot, message):
    media_pair = next(
        ((ft, getattr(message, ft)) for ft in ("document", "video", "audio")
         if getattr(message, ft, None)),
        None
    )
    if not media_pair:
        return

    file_type, media = media_pair
    media.file_type = file_type
    media.caption = message.caption or ""
    filename = media.file_name or ""
    caption = media.caption or ""

    logger.info(
        "[MOVIE-UPDATES] Incoming source=%s file=%r type=%s",
        message.chat.id, filename, file_type
    )

    try:
        success, info = await save_file(media)
        logger.info(
            "[MOVIE-UPDATES] Index result file=%r success=%s info=%s",
            filename, success, info
        )
    except Exception:
        logger.exception("[MOVIE-UPDATES] File indexing raised an error for %r", filename)
        return

    # Duplicate files are already indexed, but must still pass through
    # notification workflows. Only abort on an actual save failure.
    if not success and info != 0:
        logger.warning(
            "[MOVIE-UPDATES] Skipping notifications after indexing failure: %r",
            filename
        )
        return

    # Original all-language workflow: independent toggle and original collection.
    try:
        movie_updates_enabled = await db.movie_update_status(bot.me.id)
        logger.info(
            "[MOVIE-UPDATES] All-language toggle=%s destination=%s",
            movie_updates_enabled, MOVIE_UPDATE_CHANNEL
        )
        if movie_updates_enabled:
            await process_and_send_update(bot, filename, caption)
    except Exception:
        logger.exception("[MOVIE-UPDATES] Error processing regular movie update for %r", filename)

    # Separate Kannada-only workflow; it never changes the original workflow.
    try:
        kannada_updates_enabled = await db.kannada_movie_update_status(bot.me.id)
        is_kannada = is_kannada_single_language(filename, caption)
        logger.info(
            "[KANNADA-FILTER] %s file=%r toggle=%s destination=%s; "
            "all-language Movie Updates remains independent",
            "ACCEPT" if is_kannada else "REJECT",
            filename,
            kannada_updates_enabled,
            KANNADA_MOVIE_UPDATE_CHANNEL
        )
        if kannada_updates_enabled and is_kannada:
            await process_and_send_update(
                bot, filename, caption,
                collection=db.kannada_movie_updates,
                channel_id=KANNADA_MOVIE_UPDATE_CHANNEL,
                lock_store=kannada_locks,
                pending=kannada_pending_updates
            )
    except Exception:
        logger.exception("[MOVIE-UPDATES] Error processing Kannada-only movie update for %r", filename)


async def process_and_send_update(
    bot, filename, caption, collection=None, channel_id=None,
    lock_store=None, pending=None
):
    try:
        if collection is None:
            collection = db.movie_updates
        channel_id = MOVIE_UPDATE_CHANNEL if channel_id is None else channel_id
        lock_store = lock_store if lock_store is not None else locks
        pending = pending if pending is not None else pending_updates
        media_info = extract_media_info(filename, caption)
        base_name = media_info["base_name"]
        processed = media_info["processed"]

        async with lock_store[base_name]:
            await _process_with_lock(
                bot, filename, caption, media_info, base_name, processed,
                collection, channel_id, pending
            )
    except PyMongoError as e:
        logger.error(f"Database error in process_and_send_update: {e}")
    except Exception as e:
        logger.exception(f"Processing failed in process_and_send_update: {e}")

async def _process_with_lock(bot, filename, caption, media_info, base_name, processed, collection=None, channel_id=None, pending=None):
    if collection is None:
        collection = db.movie_updates
    channel_id = MOVIE_UPDATE_CHANNEL if channel_id is None else channel_id
    pending = pending if pending is not None else pending_updates
    movie_doc = await collection.find_one({"_id": base_name})
    error_tmdb=False
    file_data = {
        "filename": filename,
        "processed": processed,
        "quality": media_info["quality"],
        "language": media_info["language"],
        "ott_platform": media_info["ott_platform"],
        "timestamp": datetime.now(),
        "tag": media_info["tag"],
        "season": media_info["season"],
        "episode": media_info["episode"]
    }

    if not movie_doc:
        if TMDB_POSTER:
            details = await get_movie_detailsx(base_name)
            if not details or details.get("error") or (not details.get("poster_url") and not details.get("backdrop_url")):
                error_tmdb=True
                logger.info("TMDB error switching to IMDB")
                details = await get_movie_details(base_name) or {}
        else:
            details = await get_movie_details(base_name) or {}

        raw_genres = details.get("genres", "N/A")
        if isinstance(raw_genres, str):
            genre_list = [g.strip() for g in raw_genres.split(",")]
            genres = ", ".join(g for g in genre_list if g in STANDARD_GENRES) or "N/A"
        else:
            genres = ", ".join(g for g in raw_genres if g in STANDARD_GENRES) or "N/A"
        movie_doc = {
            "_id": base_name,
            "files": [file_data],
            "poster_url": details.get("backdrop_url") if LANDSCAPE_POSTER and TMDB_POSTER and details.get("backdrop_url") and not error_tmdb else details.get("poster_url"),
            "genres": genres,
            "rating": details.get("rating", "N/A"),
            "imdb_url": details.get("url", "")if not TMDB_POSTER or error_tmdb else details.get("tmdb_url"),
            "year": details.get("year") or media_info["year"],
            "tag": media_info["tag"],
            "ott_platform": media_info["ott_platform"],
            "message_id": None,
            "is_photo": False,
            "error_tmdb": error_tmdb,
            "is_backdrop": details.get("backdrop_url")
        }
        try:
            await collection.insert_one(movie_doc)
            await send_movie_update(bot, base_name, collection, channel_id)
            movie_doc = await collection.find_one({"_id": base_name})
        except DuplicateKeyError:
            movie_doc = await collection.find_one({"_id": base_name})
            if movie_doc:
                if any(f["filename"] == filename for f in movie_doc["files"]):
                    return
                await collection.update_one(
                    {"_id": base_name},
                    {"$push": {"files": file_data}}
                )
                movie_doc["files"].append(file_data)
                schedule_update(bot, base_name, collection=collection, channel_id=channel_id, pending=pending)
    else:
        if any(f["filename"] == filename for f in movie_doc["files"]):
            return
        await collection.update_one(
            {"_id": base_name},
            {"$push": {"files": file_data}}
        )
        movie_doc["files"].append(file_data)
        schedule_update(bot, base_name, collection=collection, channel_id=channel_id, pending=pending)

async def send_movie_update(bot, base_name, collection=None, channel_id=None):
    if collection is None:
        collection = db.movie_updates
    channel_id = MOVIE_UPDATE_CHANNEL if channel_id is None else channel_id
    max_retries = 3
    base_delay = 5
    for attempt in range(max_retries):
        try:
            movie_doc = await collection.find_one({"_id": base_name})
            if not movie_doc:
                return None

            text = generate_movie_message(
                movie_doc, base_name,
                kannada_only=(channel_id == KANNADA_MOVIE_UPDATE_CHANNEL)
            )
            buttons = InlineKeyboardMarkup([[
                InlineKeyboardButton(
                    'ɢᴇᴛ ғɪʟᴇs',
                    url=f"https://t.me/{temp.U_NAME}?start=getfile-{base_name.replace(' ', '-')}",
                    style=enums.ButtonStyle.PRIMARY
                )
            ]])
            size=(2560, 1440) if LANDSCAPE_POSTER and TMDB_POSTER and movie_doc.get("is_backdrop") and not movie_doc.get("error_tmdb") else (853, 1280)
            if movie_doc.get("poster_url") and not LINK_PREVIEW:
                resized_poster = await fetch_image(movie_doc["poster_url"], size)
                msg = await bot.send_photo(
                    chat_id=channel_id,
                    photo=resized_poster,
                    caption=text,
                    reply_markup=buttons,
                    parse_mode=enums.ParseMode.HTML
                )
                is_photo = True
            else:
                send_params = {
                    "chat_id": channel_id,
                    "text": text,
                    "reply_markup": buttons,
                    "parse_mode": enums.ParseMode.HTML
                }
                if movie_doc.get("poster_url") and LINK_PREVIEW:
                    send_params["invert_media"] = ABOVE_PREVIEW
                msg = await bot.send_message(**send_params)
                is_photo = False

            await collection.update_one(
                {"_id": base_name},
                {"$set": {"message_id": msg.id, "is_photo": is_photo}}
            )
            return msg
        except FloodWait as e:
            wait_time = e.value + 2
            await asyncio.sleep(wait_time)
        except Exception as e:
            logger.error(f"Failed to send movie update: {e}")
            break
    return None

async def update_movie_message(bot, base_name, collection=None, channel_id=None):
    if collection is None:
        collection = db.movie_updates
    channel_id = MOVIE_UPDATE_CHANNEL if channel_id is None else channel_id
    try:
        movie_doc = await collection.find_one({"_id": base_name})
        if not movie_doc:
            return

        text = generate_movie_message(
                movie_doc, base_name,
                kannada_only=(channel_id == KANNADA_MOVIE_UPDATE_CHANNEL)
            )
        buttons = InlineKeyboardMarkup([[
            InlineKeyboardButton(
                'ɢᴇᴛ ғɪʟᴇs',
                url=f"https://t.me/{temp.U_NAME}?start=getfile-{base_name.replace(' ', '-')}",
                style=enums.ButtonStyle.PRIMARY
            )
        ]])

        message_id = movie_doc.get("message_id")
        is_photo = movie_doc.get("is_photo", False)

        if not message_id:
            await send_movie_update(bot, base_name, collection, channel_id)
            return

        try:
            if is_photo:
                await bot.edit_message_caption(
                    chat_id=channel_id,
                    message_id=message_id,
                    caption=text,
                    reply_markup=buttons,
                    parse_mode=enums.ParseMode.HTML
                )
            else:
                await bot.edit_message_text(
                    chat_id=channel_id,
                    message_id=message_id,
                    text=text,
                    reply_markup=buttons,
                    parse_mode=enums.ParseMode.HTML,
                    invert_media=ABOVE_PREVIEW,
                    disable_web_page_preview=not LINK_PREVIEW
                )
            return
        except (MessageIdInvalid, MessageNotModified) as e:
            logger.warning(f"Message update skipped due to error: {e}")
            pass
        except Exception:
            try:
                await bot.delete_messages(
                    chat_id=channel_id,
                    message_ids=message_id
                )
                await collection.update_one(
                    {"_id": base_name},
                    {"$set": {"message_id": None, "is_photo": False}}
                )
            except Exception as e:
                logger.error(f"Error during message deletion/update in recovery: {e}")
                pass
            await send_movie_update(bot, base_name, collection, channel_id)
    except Exception as e:
        logger.error(f"Failed to update movie message for {base_name}: {e}")

def generate_movie_message(movie_doc, base_name, kannada_only=False):
    all_qualities = set()
    all_languages = set()
    all_ott_platforms = set()
    all_tags = set()
    episodes_by_season = defaultdict(set)

    for file in movie_doc["files"]:
        if file["quality"] != "N/A":
            all_qualities.update(q for q in re.split(r"[,\s]+", file["quality"]) if q)
        if file["language"] != "N/A":
            all_languages.update(l.strip() for l in file["language"].split(",") if l.strip())
        if file["ott_platform"] != "N/A":
            platforms = [p.strip() for p in file["ott_platform"].split("|") if p.strip()]
            all_ott_platforms.update(platforms)
        if file["tag"]:
            all_tags.add(file["tag"])
        if file.get("season") and file.get("episode"):
            season = file["season"]
            episode = file["episode"]
            episodes_by_season[season].add(episode)

    primary_tag = "#SERIES" if "#SERIES" in all_tags else "#MOVIE"
    epi_block = ""
    if episodes_by_season:
        episode_lines = []
        for season, episodes in sorted(episodes_by_season.items(), key=lambda x: int(x[0])):
            singles = []
            ranges = []

            for ep in episodes:
                if "-" in ep:
                    ranges.append(ep)
                else:
                    try:
                        singles.append(int(ep))
                    except ValueError:
                        ranges.append(ep)

            singles.sort()
            collapsed = []
            start = end = None
            for num in singles:
                if start is None:
                    start = end = num
                elif num == end + 1:
                    end = num
                else:
                    collapsed.append(str(start) if start == end else f"{start}-{end}")
                    start = end = num
            if start is not None:
                collapsed.append(str(start) if start == end else f"{start}-{end}")

            all_ep_parts = collapsed + sorted(ranges, key=lambda s: int(s.split("-")[0]))
            episode_lines.append(f"S{int(season)}: {', '.join(all_ep_parts)}")

        epi_str = "\n".join(episode_lines)
        if epi_str:
            epi_block = f"📺 ᴇᴘɪsᴏᴅᴇs : <b>\n{epi_str}</b>"

    genres = str(movie_doc.get("genres", "N/A") or "N/A").upper()
    def _quality_sort(value):
        return 0 if value.lower() == "4k" else int(re.search(r"\d+", value).group())
    quality_values = sorted(
        all_qualities,
        key=lambda value: 10**9 if value.lower() == "4k" else int(re.search(r"\d+", value).group())
    )

    source_values = []
    for file in movie_doc["files"]:
        for source in get_sources(file.get("filename", "")).split():
            if source and source not in source_values:
                source_values.append(source)
    source_str = " ".join(source_values)
    quality_str = f"🎞️ ǫᴜᴀʟɪᴛʏ : <b>✅ {source_str}</b>"
    language_str = ", ".join(sorted(all_languages)) if all_languages else "N/A"
    if kannada_only and language_str != "N/A":
        language_str = re.sub(r"(?<![A-Za-z])Kannada(?![A-Za-z])", "ಕನ್ನಡ", language_str, flags=re.IGNORECASE)
    ott_str = ", ".join(sorted(all_ott_platforms)) if all_ott_platforms else "N/A"
    rating=movie_doc.get("rating", "-")
    try:
        r = float(rating)
    except (TypeError, ValueError):
        r = 0.0

    rating_text = "-" if r == 0.0 else str(rating)
    year_val = str(movie_doc.get("year") or "")
    filename_display = re.sub(r"\bKiccha1\b", "", base_name, flags=re.IGNORECASE).strip()
    # Keep the movie title as plain filename text; remove emoji/symbol characters.
    filename_display = re.sub(r"[\U0001F000-\U0001FAFF\U00002600-\U000027BF\uFE0F\u200D]", "", filename_display).strip()
    if year_val and filename_display.strip().endswith(year_val):
        filename_display = filename_display.strip()[:-len(year_val)].strip()
    if kannada_only:
        # Compact caption format for the Kannada-only updates channel.
        quality_parts = []
        for file in movie_doc["files"]:
            file_sources = get_sources(file.get("filename", ""))
            file_resolutions = file.get("quality", "N/A")
            resolutions = [
                value for value in re.split(r"[,\\s]+", file_resolutions)
                if value and value.upper() != "N/A"
            ]
            sources = file_sources.split() if file_sources else []
            if sources and resolutions:
                for source in sources:
                    for resolution in resolutions:
                        item = f"{source} {resolution}"
                        if item not in quality_parts:
                            quality_parts.append(item)
            else:
                for item in sources + resolutions:
                    if item not in quality_parts:
                        quality_parts.append(item)
        quality_display = ", ".join(quality_parts) if quality_parts else "N/A"
        title_display = f"{filename_display} {year_val}".strip()
        genre_value = str(genres or "").strip()
        genre_line = (
            f"🎭 Genres : <b>{genre_value}</b>\n\n"
            if genre_value and genre_value.upper() not in {"N/A", "NA", "NONE"}
            else ""
        )
        return (
            f"<b>{title_display}</b>\n\n"
            f"🌐 Language : <b>{language_str}</b>\n\n"
            f"{genre_line}"
            f"🎥 Quality : <b>{quality_display}</b>\n\n"
            f"🗿 Powered By : <a href=\"https://t.me/SKR_updates\"><b>Click Here</b></a>\n\n"
            f"🔍 <b>Sᴇᴀʀᴄʜ → {temp.B_LINK}</b>"
        )

    return script.MOVIE_UPDATE_NOTIFY_TXT.format(
        poster_url=movie_doc.get("poster_url", ""),
        imdb_url=movie_doc.get("imdb_url", ""),
        filename=filename_display.upper(),
        source=source_str,
        tag=primary_tag,
        year=year_val,
        genres=genres,
        ott=ott_str,
        quality=quality_str,
        language=language_str,
        episodes=epi_block,
        rating=rating_text,
        search_link=temp.B_LINK
    )
