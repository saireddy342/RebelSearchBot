import asyncio
import html
import io
import logging
import os
import re
from collections import defaultdict
from datetime import datetime
from typing import Optional, Tuple

import aiohttp
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from pyrogram import Client, enums, filters
from pyrogram.errors import FloodWait, MessageIdInvalid, MessageNotModified
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup, LinkPreviewOptions
from pymongo.errors import DuplicateKeyError, PyMongoError

from database.ia_filterdb import save_file
from database.users_chats_db import db
from info import (
    ABOVE_PREVIEW,
    BAD_WORDS,
    CHANNELS,
    LANDSCAPE_POSTER,
    LINK_PREVIEW,
    MOVIE_UPDATE_CHANNEL,
    TMDB_POSTER,
)
from plugins.Dreamxfutures.Imdbposter import fetch_image, get_movie_details, get_movie_detailsx
from Script import script
from utils import temp

logger = logging.getLogger(__name__)

USE_TITLE_CARD = True
CARD_SIZE = (1280, 720)
MAX_CAPTION_LEN = 1024
TMDB_IMG_BASE = "https://image.tmdb.org/t/p/original"

IGNORE_WORDS = {
    "rarbg", "dub", "sub", "sample", "mkv", "aac", "combined",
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
    "apple", "hoichoi", "sunnxt", "viki",
} | set(BAD_WORDS or ())
IGNORE_WORDS_LOWER = {w.lower() for w in IGNORE_WORDS}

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
    "apple": "Apple TV+", "hoichoi": "Hoichoi", "sunnxt": "Sun NXT", "viki": "Viki",
}

STANDARD_GENRES = {
    "Action", "Adventure", "Animation", "Biography", "Comedy", "Crime", "Documentary",
    "Drama", "Family", "Fantasy", "Film-Noir", "History", "Horror", "Music",
    "Musical", "Mystery", "Romance", "Sci-Fi", "Sport", "Thriller", "War", "Western",
}

CLEAN_PATTERN = re.compile(r'@[^ \n\r\t\.,:;!?()\[\]{}<>\\/"\'=_%]+|\bwww\.[^\s\]\)]+|\([\@^]+\)|\[[\@^]+\]')
NORMALIZE_PATTERN = re.compile(r"[._]+|[()\[\]{}:;'–!,.?_]")
QUALITY_PATTERN = re.compile(
    r"\b(?:HDCam|HDTC|CamRip|TS|TC|TeleSync|DVDScr|DVDRip|PreDVD|"
    r"WEBRip|WEB-DL|TVRip|HDTV|WEB DL|WebDl|BluRay|BRRip|BDRip|"
    r"360p|480p|720p|1080p|2160p|4K|1440p|540p|240p|140p|HEVC|HDRip)\b",
    re.IGNORECASE,
)
YEAR_PATTERN = re.compile(r"(?<![A-Za-z0-9])(?:19|20)\d{2}(?![A-Za-z0-9])")
RANGE_REGEX = re.compile(r"\bS(\d{1,2})[^\w\n\r]*E(?:p(?:isode)?)?0*(\d{1,2})\s*(?:to|-)\s*(?:E(?:p(?:isode)?)?)?0*(\d{1,2})", re.IGNORECASE)
SINGLE_REGEX = re.compile(r"\bS(\d{1,2})[^\w\n\r]*E(?:p(?:isode)?)?0*(\d{1,3})", re.IGNORECASE)
NAMED_REGEX = re.compile(r"Season\s*0*(\d{1,2})[\s\-,:]*Ep(?:isode)?\s*0*(\d{1,3})", re.IGNORECASE)
EP_ONLY_RANGE = re.compile(r"\b(?:EP|Episode)0*(\d{1,3})\s*-\s*0*(\d{1,3})\b", re.IGNORECASE)
SEASON_EPISODE_TOKEN_REGEX = re.compile(
    r"\b(?:S\d{1,2}(?:E\d{1,2})?|E\d{1,2}|\d{1,2}x\d{1,2}|Season\s*\d{1,2}|Ep(?:isode)?\.?\s*\d{1,3}|Episode\s*\d{1,3}|Part\s*\d{1,2})\b",
    re.IGNORECASE,
)
TRAILING_YEAR_REGEX = re.compile(r"\(?\b(19|20)\d{2}\b\)?\s*$")
YEAR_EXTRACT_REGEX = re.compile(r"(19|20)\d{2}")
SEPARATORS_REGEX = re.compile(r"[_\.\-]+")
TOKEN_SPLIT_REGEX = re.compile(r"[^a-z0-9]+")

MEDIA_FILTER = filters.document | filters.video | filters.audio
locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
pending_updates: dict[str, asyncio.TimerHandle] = {}
background_tasks: set[asyncio.Task] = set()


def _tokens(text: str) -> set[str]:
    return {t for t in TOKEN_SPLIT_REGEX.split((text or "").lower()) if t}


def clean_mentions_links(text: str) -> str:
    return CLEAN_PATTERN.sub("", text or "").strip()


def normalize(s: str) -> str:
    s = NORMALIZE_PATTERN.sub(" ", s or "")
    return " ".join(s.split())


def remove_ignored_words(text: str) -> str:
    return " ".join(word for word in (text or "").split() if word.lower() not in IGNORE_WORDS_LOWER)


def get_qualities(text: str) -> str:
    qualities = QUALITY_PATTERN.findall(text or "")
    return ", ".join(dict.fromkeys(qualities)) if qualities else "N/A"


def extract_ott_platform(text: str) -> str:
    tokens = _tokens(text)
    platforms = sorted({plat for key, plat in OTT_PLATFORMS.items() if key in tokens})
    return " | ".join(platforms) if platforms else "N/A"


def extract_season_episode(filename: str) -> Tuple[Optional[int], Optional[str]]:
    if m := EP_ONLY_RANGE.search(filename):
        return 1, f"{int(m.group(1))}-{int(m.group(2))}"
    for pattern in (RANGE_REGEX, SINGLE_REGEX, NAMED_REGEX):
        if m := pattern.search(filename):
            season = int(m.group(1))
            ep = f"{m.group(2)}-{m.group(3)}" if pattern == RANGE_REGEX else m.group(2)
            return season, ep
    return None, None


def _log_task_exception(task: asyncio.Task) -> None:
    background_tasks.discard(task)
    if not task.cancelled():
        exc = task.exception()
        if exc:
            logger.error("Scheduled movie update failed: %s", exc)


def schedule_update(client: Client, base_name: str, delay: int = 5) -> None:
    handle = pending_updates.get(base_name)
    if handle and not handle.cancelled():
        handle.cancel()

    loop = asyncio.get_running_loop()

    def _spawn() -> None:
        pending_updates.pop(base_name, None)
        task = asyncio.create_task(update_movie_message(client, base_name))
        background_tasks.add(task)
        task.add_done_callback(_log_task_exception)

    pending_updates[base_name] = loop.call_later(delay, _spawn)


def _strip_season_episode_tokens(name: str) -> str:
    if not name:
        return name
    year_match = TRAILING_YEAR_REGEX.search(name)
    year_part = ""
    if year_match:
        year_part = year_match.group(0)
        name = name[:year_match.start()].strip()

    name = SEASON_EPISODE_TOKEN_REGEX.sub(" ", name)
    name = SEPARATORS_REGEX.sub(" ", name)
    name = " ".join(name.split())

    if year_part and (y := YEAR_EXTRACT_REGEX.search(year_part)):
        name = f"{name} {y.group(0)}".strip()
    return name


def extract_media_info(filename: str, caption: str) -> dict:
    filename_norm = normalize(clean_mentions_links(filename or "").title())
    caption_clean = clean_mentions_links(caption).lower() if caption else ""
    unified = f"{caption_clean} {filename_norm.lower()}".strip()
    tokens = _tokens(unified)

    season = episode = year = None
    tag = "#MOVIE"
    processed_raw = base_raw = filename_norm

    cap_quality = get_qualities(caption_clean)
    file_quality = get_qualities(filename_norm.lower())
    quality = cap_quality if cap_quality != "N/A" else file_quality

    ott_platform = extract_ott_platform(unified)
    lang_values = sorted({CAPTION_LANGUAGES[k] for k in CAPTION_LANGUAGES if k in tokens})
    language = ", ".join(lang_values) if lang_values else "N/A"

    season, episode = extract_season_episode(filename_norm)
    if season is not None:
        tag = "#SERIES"
        match = (
            RANGE_REGEX.search(filename_norm)
            or SINGLE_REGEX.search(filename_norm)
            or NAMED_REGEX.search(filename_norm)
            or EP_ONLY_RANGE.search(filename_norm)
        )
        if match:
            start_idx, end_idx = match.start(), match.end()
            processed_raw = filename_norm[:end_idx]
            base_raw = filename_norm[:start_idx]
            if year_match := YEAR_PATTERN.search(filename_norm.lower()[end_idx:]):
                y = year_match.group(0)
                yi = filename_norm.lower().find(y, end_idx)
                if yi != -1:
                    processed_raw = filename_norm[:yi + 4]
                    base_raw += f" {y}"
    elif year_match := YEAR_PATTERN.search(unified):
        year = year_match.group(0)
        year_idx = filename_norm.lower().find(year.lower())
        if year_idx != -1:
            processed_raw = filename_norm[:year_idx + 4]
            base_raw = processed_raw
    elif qual_match := QUALITY_PATTERN.search(unified):
        qual_idx = filename_norm.lower().find(qual_match.group(0).lower())
        if qual_idx != -1:
            processed_raw = filename_norm[:qual_idx]
            base_raw = processed_raw

    base_name = normalize(remove_ignored_words(normalize(base_raw)))
    if year and year not in base_name:
        base_name = f"{base_name} {year}".strip()

    if base_name.endswith(")"):
        base_name = re.sub(r"\s+\(\d{4}\)$", "", base_name)
        if year:
            base_name = f"{base_name} {year}".strip()

    base_name = _strip_season_episode_tokens(base_name)
    if not base_name:
        base_name = normalize(remove_ignored_words(normalize(processed_raw))) or filename_norm

    return {
        "processed": normalize(processed_raw),
        "base_name": base_name,
        "tag": tag,
        "season": season,
        "episode": episode,
        "year": year,
        "quality": quality,
        "ott_platform": ott_platform,
        "language": language,
    }


# ---------------------------------------------------------------------------
# Title Card Generator (Pillow + Resilient Image Fetching)
# ---------------------------------------------------------------------------
def _normalize_image_url(url: Optional[str]) -> Optional[str]:
    if not url or not isinstance(url, str):
        return None
    url = url.strip()
    if url.startswith("//"):
        return f"https:{url}"
    if url.startswith("/"):
        return f"{TMDB_IMG_BASE}{url}"
    return url


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "DejaVuSans-Bold.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "DejaVuSans.ttf",
        ]
    )
    for path in candidates:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            continue
    return ImageFont.load_default()


def _to_pil_image(source) -> Optional[Image.Image]:
    if source is None:
        return None
    if isinstance(source, Image.Image):
        return source.copy().convert("RGB")
    if isinstance(source, (bytes, bytearray)):
        if not source:
            return None
        try:
            with Image.open(io.BytesIO(source)) as img:
                return img.convert("RGB")
        except Exception:
            return None
    if isinstance(source, io.BytesIO):
        try:
            source.seek(0)
            with Image.open(source) as img:
                return img.convert("RGB")
        except Exception:
            return None
    if isinstance(source, (str, os.PathLike)):
        path = os.fspath(source)
        if not os.path.exists(path):
            return None
        try:
            with Image.open(path) as img:
                return img.convert("RGB")
        except Exception:
            return None
    return None


async def _download_image_bytes(url: str, timeout_sec: float = 12.0) -> Optional[bytes]:
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; MediaBot/1.0)",
        "Accept": "image/*,*/*;q=0.8",
    }
    timeout = aiohttp.ClientTimeout(total=timeout_sec)
    try:
        async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
            async with session.get(url) as resp:
                if resp.status != 200:
                    return None
                data = await resp.read()
                return data or None
    except Exception as e:
        logger.debug("Direct image download failed for %s: %s", url, e)
        return None


async def _load_image_resilient(url: Optional[str], size: tuple[int, int]) -> Optional[Image.Image]:
    norm_url = _normalize_image_url(url)
    if not norm_url:
        return None

    raw = None
    try:
        raw = await fetch_image(norm_url, size)
    except Exception as e:
        logger.debug("fetch_image failed for %s: %s", norm_url, e)

    img = _to_pil_image(raw)
    if img is not None:
        return img

    downloaded = await _download_image_bytes(norm_url)
    img = _to_pil_image(downloaded)
    if img is None:
        logger.warning("Could not decode poster/backdrop image from %s", norm_url)
    return img


def _draw_rounded_rect(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int, int, int],
    radius: int,
    fill=None,
    outline=None,
    width: int = 1,
) -> None:
    draw.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=width)


def _fit_poster(poster: Optional[Image.Image], size: tuple[int, int]) -> Image.Image:
    w, h = size
    if poster is None:
        return Image.new("RGB", size, (28, 32, 40))
    src_w, src_h = poster.size
    scale = max(w / src_w, h / src_h)
    resized = poster.resize((max(1, int(src_w * scale)), max(1, int(src_h * scale))), Image.Resampling.LANCZOS)
    left = (resized.width - w) // 2
    top = (resized.height - h) // 2
    return resized.crop((left, top, left + w, top + h))


def _wrap_lines(draw: ImageDraw.ImageDraw, text: str, font, max_width: int, max_lines: int) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current = ""
    used = 0
    for word in words:
        candidate = f"{current} {word}".strip()
        bbox = draw.textbbox((0, 0), candidate, font=font)
        if bbox[2] - bbox[0] <= max_width:
            current = candidate
            used += 1
        else:
            if current:
                lines.append(current)
            if len(lines) >= max_lines:
                break
            current = word
            used += 1
    if len(lines) < max_lines and current:
        lines.append(current)
    if used < len(words) and lines:
        last = lines[-1].rstrip(". ")
        while last and draw.textbbox((0, 0), f"{last}...", font=font)[2] > max_width:
            last = last[:-1].rstrip()
        lines[-1] = f"{last}..."
    return lines


def _render_title_card_sync(
    poster_img: Optional[Image.Image],
    backdrop_img: Optional[Image.Image],
    movie_doc: dict,
    base_name: str,
    bot_username: str,
) -> bytes:
    canvas_w, canvas_h = CARD_SIZE
    bg_source = backdrop_img or poster_img
    if bg_source:
        bg = _fit_poster(bg_source, (canvas_w, canvas_h)).filter(ImageFilter.GaussianBlur(radius=26))
        dark_veil = Image.new("RGBA", (canvas_w, canvas_h), (12, 14, 18, 165))
        base = Image.alpha_composite(bg.convert("RGBA"), dark_veil)
    else:
        base = Image.new("RGBA", (canvas_w, canvas_h), (18, 21, 27, 255))

    pad_x, pad_y = 48, 38
    panel_box = (pad_x, pad_y, canvas_w - pad_x, canvas_h - pad_y)
    panel_layer = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
    p_draw = ImageDraw.Draw(panel_layer)
    _draw_rounded_rect(
        p_draw,
        panel_box,
        radius=28,
        fill=(18, 21, 27, 232),
        outline=(255, 255, 255, 38),
        width=2,
    )
    base = Image.alpha_composite(base, panel_layer)
    draw = ImageDraw.Draw(base)

    handle_text = f"@{(bot_username or 'BOT').lstrip('@').upper()}"
    f_badge = _load_font(18, bold=True)
    hb = draw.textbbox((0, 0), handle_text, font=f_badge)
    badge_w = (hb[2] - hb[0]) + 46
    badge_h = 38
    bx1 = canvas_w - pad_x - 28
    bx0 = bx1 - badge_w
    by0 = pad_y + 24
    by1 = by0 + badge_h
    _draw_rounded_rect(draw, (bx0, by0, bx1, by1), radius=19, fill=(32, 37, 46, 240), outline=(255, 255, 255, 30), width=1)
    draw.ellipse((bx0 + 14, by0 + 14, bx0 + 24, by0 + 24), fill=(74, 222, 128, 255))
    draw.text((bx0 + 34, by0 + 9), handle_text, font=f_badge, fill=(235, 240, 248, 255))

    poster_x0, poster_y0 = pad_x + 34, pad_y + 34
    poster_w, poster_h = 330, canvas_h - (pad_y * 2) - 68
    poster_fitted = _fit_poster(poster_img or backdrop_img, (poster_w, poster_h)).convert("RGBA")

    poster_mask = Image.new("L", (poster_w, poster_h), 0)
    ImageDraw.Draw(poster_mask).rounded_rectangle((0, 0, poster_w, poster_h), radius=22, fill=255)
    base.paste(poster_fitted, (poster_x0, poster_y0), poster_mask)

    langs = sorted({
        lang.strip()
        for f in movie_doc.get("files", [])
        for lang in (f.get("language") or "").split(",")
        if lang.strip() and lang.strip() != "N/A"
    })
    if langs:
        strip_h = 36
        sy0 = poster_y0 + poster_h - strip_h
        strip_layer = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
        s_draw = ImageDraw.Draw(strip_layer)
        _draw_rounded_rect(s_draw, (poster_x0, sy0, poster_x0 + poster_w, poster_y0 + poster_h), radius=14, fill=(10, 12, 16, 225))
        lang_str = " • ".join(langs[:5])
        f_lang = _load_font(15, bold=True)
        lb = s_draw.textbbox((0, 0), lang_str, font=f_lang)
        s_draw.text(
            (poster_x0 + (poster_w - (lb[2] - lb[0])) // 2, sy0 + 9),
            lang_str,
            font=f_lang,
            fill=(242, 245, 249, 255),
        )
        base = Image.alpha_composite(base, strip_layer)
        draw = ImageDraw.Draw(base)

    rx0 = poster_x0 + poster_w + 42
    rx1 = canvas_w - pad_x - 32
    rw = rx1 - rx0
    ry = pad_y + 74

    title_str = base_name
    year_val = str(movie_doc.get("year") or "")
    if year_val and title_str.endswith(year_val):
        title_str = title_str[: -len(year_val)].strip()
    title_str = title_str.upper()

    f_title = _load_font(56, bold=True)
    title_lines = _wrap_lines(draw, title_str, f_title, rw, max_lines=2)
    for line in title_lines:
        draw.text((rx0, ry), line, font=f_title, fill=(248, 250, 252, 255))
        ry += 62
    ry += 10

    f_meta = _load_font(18, bold=True)
    rating_val = movie_doc.get("rating")
    rating_label = f"★ {rating_val}" if rating_val not in (None, "", "N/A", "-") else "★ N/A"
    media_type = "SERIES" if movie_doc.get("tag") == "#SERIES" else "MOVIE"
    pills = [rating_label, "TMDb" if not movie_doc.get("error_tmdb") else "IMDb"]
    if year_val:
        pills.append(year_val)
    if movie_doc.get("runtime"):
        pills.append(str(movie_doc["runtime"]))
    pills.append(media_type)

    px = rx0
    for idx, pill in enumerate(pills):
        pb = draw.textbbox((0, 0), pill, font=f_meta)
        pw = (pb[2] - pb[0]) + 26
        fill_col = (245, 197, 24, 255) if idx == 0 else (37, 42, 52, 245)
        text_col = (18, 20, 24, 255) if idx == 0 else (228, 233, 240, 255)
        _draw_rounded_rect(draw, (px, ry, px + pw, ry + 36), radius=8, fill=fill_col)
        draw.text((px + 13, ry + 8), pill, font=f_meta, fill=text_col)
        px += pw + 10
    ry += 54

    genres_raw = movie_doc.get("genres", "")
    genres = [g.strip().upper() for g in genres_raw.split(",") if g.strip() and g.strip() != "N/A"][:4]
    if genres:
        gx = rx0
        f_genre = _load_font(15, bold=True)
        for g in genres:
            gb = draw.textbbox((0, 0), g, font=f_genre)
            gw = (gb[2] - gb[0]) + 34
            _draw_rounded_rect(draw, (gx, ry, gx + gw, ry + 32), radius=16, fill=(28, 33, 42, 230), outline=(255, 255, 255, 28), width=1)
            draw.ellipse((gx + 11, ry + 13, gx + 17, ry + 19), fill=(245, 158, 11, 255))
            draw.text((gx + 23, ry + 7), g, font=f_genre, fill=(212, 219, 228, 255))
            gx += gw + 10
        ry += 48

    draw.line((rx0, ry, rx1, ry), fill=(255, 255, 255, 28), width=1)
    ry += 20

    draw.rectangle((rx0, ry + 2, rx0 + 5, ry + 22), fill=(245, 158, 11, 255))
    f_sec = _load_font(17, bold=True)
    draw.text((rx0 + 14, ry + 2), "STORYLINE", font=f_sec, fill=(245, 197, 24, 255))
    ry += 34

    overview = (movie_doc.get("overview") or "No storyline available yet.").strip()
    f_body = _load_font(21, bold=False)
    body_lines = _wrap_lines(draw, overview, f_body, rw, max_lines=5)
    for line in body_lines:
        draw.text((rx0, ry), line, font=f_body, fill=(224, 230, 238, 255))
        ry += 31

    qy1 = canvas_h - pad_y - 34
    qy0 = qy1 - 68
    _draw_rounded_rect(draw, (rx0, qy0, rx1, qy1), radius=10, fill=(25, 29, 37, 240), outline=(255, 255, 255, 24), width=1)
    draw.rectangle((rx0, qy0 + 10, rx0 + 6, qy1 - 10), fill=(245, 197, 24, 255))
    quote_src = (movie_doc.get("tagline") or overview).strip()
    quote_lines = _wrap_lines(draw, f'"{quote_src}"', _load_font(18, bold=False), rw - 36, max_lines=1)
    if quote_lines:
        draw.text((rx0 + 20, qy0 + 23), quote_lines[0], font=_load_font(18, bold=False), fill=(214, 220, 228, 255))

    out = io.BytesIO()
    base.convert("RGB").save(out, format="JPEG", quality=92, optimize=True)
    return out.getvalue()


async def build_title_card(movie_doc: dict, base_name: str, bot_username: str) -> Optional[bytes]:
    poster_img, backdrop_img = await asyncio.gather(
        _load_image_resilient(movie_doc.get("poster_url"), (853, 1280)),
        _load_image_resilient(movie_doc.get("backdrop_url"), (1280, 720)),
    )
    if poster_img is None and backdrop_img is None:
        return None
    return await asyncio.to_thread(
        _render_title_card_sync,
        poster_img,
        backdrop_img,
        movie_doc,
        base_name,
        bot_username,
    )


# ---------------------------------------------------------------------------
# Pyrogram Handlers & DB Pipeline
# ---------------------------------------------------------------------------
@Client.on_message(filters.chat(CHANNELS) & MEDIA_FILTER)
async def media_handler(client: Client, message):
    media = next(
        (getattr(message, ft) for ft in ("document", "video", "audio") if getattr(message, ft, None)),
        None,
    )
    if not media:
        return

    file_type = next(ft for ft in ("document", "video", "audio") if getattr(message, ft, None))
    filename = (
        getattr(media, "file_name", None)
        or getattr(media, "title", None)
        or f"media_{getattr(media, 'file_unique_id', message.id)}"
    )
    caption = message.caption or ""

    media.file_type = file_type
    media.caption = caption
    success, _ = await save_file(media)
    if not success:
        return

    try:
        if await db.movie_update_status(temp.ME):
            await process_and_send_update(client, filename, caption)
    except Exception:
        logger.exception("Error processing media")


async def process_and_send_update(client: Client, filename: str, caption: str) -> None:
    media_info = extract_media_info(filename, caption)
    base_name = media_info["base_name"]
    processed = media_info["processed"]
    lock = locks[base_name]

    try:
        async with lock:
            await _process_with_lock(client, filename, media_info, base_name, processed)
    except PyMongoError as e:
        logger.error("Database error in process_and_send_update: %s", e)
    except Exception:
        logger.exception("Processing failed in process_and_send_update")
    finally:
        if not lock.locked() and base_name not in pending_updates:
            locks.pop(base_name, None)


async def _process_with_lock(client: Client, filename: str, media_info: dict, base_name: str, processed: str) -> None:
    if not hasattr(db, "movie_updates"):
        db.movie_updates = db.db.movie_updates

    file_data = {
        "filename": filename,
        "processed": processed,
        "quality": media_info["quality"],
        "language": media_info["language"],
        "ott_platform": media_info["ott_platform"],
        "timestamp": datetime.now(),
        "tag": media_info["tag"],
        "season": media_info["season"],
        "episode": media_info["episode"],
    }

    movie_doc = await db.movie_updates.find_one({"_id": base_name})
    if not movie_doc:
        error_tmdb = False
        if TMDB_POSTER:
            details = await get_movie_detailsx(base_name)
            if not details or details.get("error") or (not details.get("poster_url") and not details.get("backdrop_url")):
                error_tmdb = True
                logger.info("TMDB error switching to IMDb for %s", base_name)
                details = await get_movie_details(base_name) or {}
        else:
            details = await get_movie_details(base_name) or {}

        raw_genres = details.get("genres", "N/A")
        genre_list = raw_genres.split(",") if isinstance(raw_genres, str) else list(raw_genres or [])
        genres = ", ".join(g.strip() for g in genre_list if g.strip() in STANDARD_GENRES) or "N/A"

        movie_doc = {
            "_id": base_name,
            "files": [file_data],
            "poster_url": details.get("poster_url"),
            "backdrop_url": details.get("backdrop_url"),
            "overview": details.get("overview") or details.get("plot") or "",
            "tagline": details.get("tagline") or "",
            "runtime": details.get("runtime") or "",
            "genres": genres,
            "rating": details.get("rating", "N/A"),
            "imdb_url": details.get("url", "") if (not TMDB_POSTER or error_tmdb) else details.get("tmdb_url"),
            "year": details.get("year") or media_info["year"],
            "tag": media_info["tag"],
            "ott_platform": media_info["ott_platform"],
            "message_id": None,
            "is_photo": False,
            "error_tmdb": error_tmdb,
            "is_backdrop": bool(details.get("backdrop_url")),
        }
        try:
            await db.movie_updates.insert_one(movie_doc)
            await send_movie_update(client, base_name)
            return
        except DuplicateKeyError:
            movie_doc = await db.movie_updates.find_one({"_id": base_name})
            if not movie_doc:
                return

    if any(f.get("filename") == filename for f in movie_doc.get("files", [])):
        return
    await db.movie_updates.update_one({"_id": base_name}, {"$push": {"files": file_data}})
    schedule_update(client, base_name)


def _build_buttons(base_name: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(text="RᴇQᴜᴇꜱᴛ Hᴇʀᴇ", url="https://t.me/+FaugzRUDmR05N2E1", ),
            InlineKeyboardButton(
                "📁 ɢᴇᴛ ғɪʟᴇs",
                url=f"https://t.me/{temp.U_NAME}?start=getfile-{base_name.replace(' ', '-')}",
            ),
        ],
        [

          InlineKeyboardButton(text="Mᴀɪɴ Cʜᴀɴɴᴇʟ", url="https://t.me/pakhirrobot",
    ),
       
     ],
    ])


async def _prepare_card_photo(movie_doc: dict, base_name: str):
    if USE_TITLE_CARD:
        card_bytes = await build_title_card(movie_doc, base_name, getattr(temp, "U_NAME", "BOT"))
        if card_bytes:
            bio = io.BytesIO(card_bytes)
            bio.name = f"{base_name[:32].replace(' ', '_')}_card.jpg"
            return bio

    poster_url = (
        movie_doc.get("backdrop_url")
        if LANDSCAPE_POSTER and TMDB_POSTER and movie_doc.get("backdrop_url") and not movie_doc.get("error_tmdb")
        else movie_doc.get("poster_url")
    )
    if not poster_url:
        return None
    size = (2560, 1440) if poster_url == movie_doc.get("backdrop_url") else (853, 1280)
    img = await _load_image_resilient(poster_url, size)
    if not img:
        return None
    bio = io.BytesIO()
    img.save(bio, format="JPEG", quality=90)
    bio.seek(0)
    bio.name = "poster.jpg"
    return bio


def _trim_caption(text: str, limit: int = MAX_CAPTION_LEN) -> str:
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    if "\n" in cut:
        cut = cut.rsplit("\n", 1)[0]
    return f"{cut}…"


async def send_movie_update(client: Client, base_name: str):
    for _ in range(3):
        try:
            movie_doc = await db.movie_updates.find_one({"_id": base_name})
            if not movie_doc:
                return None

            text = _trim_caption(generate_movie_message(movie_doc, base_name))
            buttons = _build_buttons(base_name)
            photo = await _prepare_card_photo(movie_doc, base_name) if not LINK_PREVIEW else None

            if photo:
                msg = await client.send_photo(
                    chat_id=MOVIE_UPDATE_CHANNEL,
                    photo=photo,
                    caption=text,
                    reply_markup=buttons,
                    parse_mode=enums.ParseMode.HTML,
                )
                is_photo = True
            else:
                send_params = {
                    "chat_id": MOVIE_UPDATE_CHANNEL,
                    "text": text,
                    "reply_markup": buttons,
                    "parse_mode": enums.ParseMode.HTML,
                }
                if movie_doc.get("poster_url") and LINK_PREVIEW:
                    send_params["link_preview_options"] = LinkPreviewOptions(is_disabled=False, show_above_text=ABOVE_PREVIEW)
                else:
                    send_params["link_preview_options"] = LinkPreviewOptions(is_disabled=not LINK_PREVIEW)
                msg = await client.send_message(**send_params)
                is_photo = False

            await db.movie_updates.update_one(
                {"_id": base_name},
                {"$set": {"message_id": msg.id, "is_photo": is_photo}},
            )
            return msg
        except FloodWait as e:
            await asyncio.sleep(e.value + 2)
        except Exception as e:
            logger.error("Failed to send movie update: %s", e)
            break
    return None


async def update_movie_message(client: Client, base_name: str) -> None:
    lock = locks[base_name]
    try:
        async with lock:
            movie_doc = await db.movie_updates.find_one({"_id": base_name})
            if not movie_doc:
                return

            text = _trim_caption(generate_movie_message(movie_doc, base_name))
            buttons = _build_buttons(base_name)
            message_id = movie_doc.get("message_id")
            is_photo = movie_doc.get("is_photo", False)

            if not message_id:
                await send_movie_update(client, base_name)
                return

            try:
                if is_photo:
                    await client.edit_message_caption(
                        chat_id=MOVIE_UPDATE_CHANNEL,
                        message_id=message_id,
                        caption=text,
                        reply_markup=buttons,
                        parse_mode=enums.ParseMode.HTML,
                    )
                else:
                    await client.edit_message_text(
                        chat_id=MOVIE_UPDATE_CHANNEL,
                        message_id=message_id,
                        text=text,
                        reply_markup=buttons,
                        parse_mode=enums.ParseMode.HTML,
                        link_preview_options=LinkPreviewOptions(is_disabled=not LINK_PREVIEW, show_above_text=ABOVE_PREVIEW),
                    )
                return
            except MessageNotModified:
                return
            except MessageIdInvalid as e:
                logger.warning("Message update skipped: %s", e)
                return
            except Exception:
                try:
                    await client.delete_messages(chat_id=MOVIE_UPDATE_CHANNEL, message_ids=message_id)
                    await db.movie_updates.update_one(
                        {"_id": base_name},
                        {"$set": {"message_id": None, "is_photo": False}},
                    )
                except Exception as e:
                    logger.error("Error during message deletion recovery: %s", e)
                await send_movie_update(client, base_name)
    except Exception as e:
        logger.error("Failed to update movie message for %s: %s", base_name, e)
    finally:
        if not lock.locked() and base_name not in pending_updates:
            locks.pop(base_name, None)


def _safe_range_start(ep_range: str) -> int:
    try:
        return int(str(ep_range).split("-", 1)[0])
    except (ValueError, TypeError):
        return 10**9


def generate_movie_message(movie_doc: dict, base_name: str) -> str:
    all_qualities = set()
    all_languages = set()
    all_ott_platforms = set()
    all_tags = set()
    episodes_by_season: defaultdict[int, set[str]] = defaultdict(set)

    for file in movie_doc.get("files", []):
        if file.get("quality") and file["quality"] != "N/A":
            all_qualities.update(q.strip() for q in file["quality"].split(",") if q.strip())
        if file.get("language") and file["language"] != "N/A":
            all_languages.update(lang.strip() for lang in file["language"].split(",") if lang.strip())
        if file.get("ott_platform") and file["ott_platform"] != "N/A":
            all_ott_platforms.update(p.strip() for p in file["ott_platform"].split("|") if p.strip())
        if file.get("tag"):
            all_tags.add(file["tag"])
        if file.get("season") and file.get("episode"):
            episodes_by_season[int(file["season"])].add(str(file["episode"]))

    primary_tag = "#SERIES" if "#SERIES" in all_tags else "#MOVIE"
    epi_block = ""
    if episodes_by_season:
        episode_lines = []
        for season, episodes in sorted(episodes_by_season.items()):
            singles, ranges = [], []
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

            all_ep_parts = collapsed + sorted(ranges, key=_safe_range_start)
            episode_lines.append(f"S{season}: {', '.join(all_ep_parts)}")

        epi_str = "\n".join(episode_lines)
        if epi_str:
            epi_block = f"📺 Sᴇᴀꜱᴏɴ/ᴇᴘɪsᴏᴅᴇs : <b>\n{html.escape(epi_str)}</b>"

    rating = movie_doc.get("rating", "-")
    try:
        rating_text = "-" if float(rating) == 0.0 else str(rating)
    except (TypeError, ValueError):
        rating_text = "-"

    year_val = str(movie_doc.get("year") or "")
    filename_display = base_name
    if year_val and filename_display.strip().endswith(year_val):
        filename_display = filename_display.strip()[: -len(year_val)].strip()

    return script.MOVIE_UPDATE_NOTIFY_TXT.format(
        poster_url=html.escape(str(movie_doc.get("poster_url") or ""), quote=True),
        imdb_url=html.escape(str(movie_doc.get("imdb_url") or ""), quote=True),
        filename=html.escape(filename_display),
        tag=html.escape(primary_tag),
        year=html.escape(year_val),
        genres=html.escape(str(movie_doc.get("genres", "N/A"))),
        ott=html.escape(", ".join(sorted(all_ott_platforms)) if all_ott_platforms else "N/A"),
        quality=html.escape(", ".join(sorted(all_qualities)) if all_qualities else "N/A"),
        language=html.escape(", ".join(sorted(all_languages)) if all_languages else "N/A"),
        episodes=epi_block,
        rating=html.escape(rating_text),
        search_link=html.escape(str(temp.B_LINK or ""), quote=True),
    )
