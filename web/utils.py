import jinja2
from info import *
import urllib.parse
import logging
import aiohttp
from pyrogram import Client
from typing import Any, Optional
from pyrogram.types import Message
from pyrogram.file_id import FileId
from pyrogram.raw.types.messages import Messages
from .exceptions import FIleNotFound, InvalidHash
from . import techifybots

async def parse_file_id(message: "Message") -> Optional[FileId]:
    media = get_media_from_message(message)
    if media:
        return FileId.decode(media.file_id)

async def parse_file_unique_id(message: "Messages") -> Optional[str]:
    media = get_media_from_message(message)
    if media:
        return media.file_unique_id

async def get_file_ids(client: Client, chat_id: int, id: int) -> Optional[FileId]:
    message = await client.get_messages(chat_id, id)
    if message.empty:
        raise FIleNotFound
    media = get_media_from_message(message)
    if media is None:
        raise FIleNotFound
    file_unique_id = await parse_file_unique_id(message)
    file_id = await parse_file_id(message)
    setattr(file_id, "file_size", getattr(media, "file_size", 0))
    setattr(file_id, "mime_type", getattr(media, "mime_type", ""))
    setattr(file_id, "file_name", getattr(media, "file_name", ""))
    setattr(file_id, "unique_id", file_unique_id)
    return file_id

def get_media_from_message(message: "Message") -> Any:
    media_types = (
        "audio",
        "document",
        "photo",
        "sticker",
        "animation",
        "video",
        "voice",
        "video_note",
    )
    for attr in media_types:
        media = getattr(message, attr, None)
        if media:
            return media

def get_hash(media_msg: Message) -> str:
    media = get_media_from_message(media_msg)
    return getattr(media, "file_unique_id", "")[:6]

def get_name(media_msg: Message) -> str:
    media = get_media_from_message(media_msg)
    return getattr(media, 'file_name', "")

def get_media_file_size(m):
    media = get_media_from_message(m)
    return getattr(media, "file_size", 0)

def humanbytes(size):
    if not size:
        return ""
    power = 2**10
    n = 0
    Dic_powerN = {0: ' ', 1: 'Ki', 2: 'Mi', 3: 'Gi', 4: 'Ti'}
    while size > power:
        size /= power
        n += 1
    return str(round(size, 2)) + " " + Dic_powerN[n] + 'B'

# Autoescape is ON: file names come from Telegram and must never be trusted as HTML/JS.
_jinja_env = jinja2.Environment(autoescape=True)
_template = None


def _get_template():
    global _template
    if _template is None:
        with open("web/techifybots.html", encoding="utf-8") as f:
            _template = _jinja_env.from_string(f.read())
    return _template


async def render_page(id, secure_hash, exp=None):
    file_data = await get_file_ids(techifybots, int(BIN_CHANNEL), int(id))
    query = urllib.parse.urlencode({"hash": secure_hash or "", "exp": exp or 0})
    src = urllib.parse.urljoin(
        URL,
        f"{int(id)}/{urllib.parse.quote(file_data.file_name or 'file', safe='')}?{query}",
    )
    file_size = humanbytes(file_data.file_size)
    file_name = (file_data.file_name or "file").replace("_", " ")
    return _get_template().render(
        file_name=file_name,
        file_url=src,
        file_size=file_size,
        file_unique_id=file_data.unique_id,
    )
