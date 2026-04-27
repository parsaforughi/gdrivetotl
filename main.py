"""ربات تلگرام: دریافت لینک گوگل درایو و ارسال فایل (لینک عمومی)."""

from __future__ import annotations

import asyncio
import logging
import os
import re
from pathlib import Path

import aiohttp
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import FSInputFile, Message
from dotenv import load_dotenv

from drive_download import download_public_drive_file, extract_drive_file_id

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("drive_bot")

DEFAULT_MAX = 48 * 1024 * 1024  # زیر سقف ~۵۰ مگ تلگرام برای Bot API معمولی

URL_LIKE = re.compile(
    r"https?://(?:drive|docs)\.google\.com/\S+",
    re.I,
)


def _max_bytes() -> int:
    raw = os.environ.get("MAX_DOWNLOAD_BYTES", str(DEFAULT_MAX))
    try:
        return max(1_048_576, int(raw))  # حداقل ۱ مگ
    except ValueError:
        return DEFAULT_MAX


async def cmd_start(message: Message) -> None:
    await message.answer(
        "لینک **گوگل درایو** (فایل، حالت «هر کسی با لینک») را بفرست.\n"
        "حداکثر حجم تقریباً مطابق محدودیت ارسال ربات تلگرام است.\n\n"
        "دستورها: /start /help",
        parse_mode="Markdown",
    )


async def cmd_help(message: Message) -> None:
    await message.answer(
        "• لینک باید مربوط به **یک فایل** باشد (نه پوشه).\n"
        "• دسترسی: «هر کسی که لینک را دارد» / Viewer.\n"
        "• اگر دانلود نشد، لینک را دوباره با دسترسی باز بررسی کنید.",
        parse_mode="Markdown",
    )


async def handle_text(message: Message, bot: Bot) -> None:
    text = (message.text or "").strip()
    if not text:
        return

    file_id = extract_drive_file_id(text)
    if not file_id and URL_LIKE.search(text):
        await message.answer(
            "لینک درایو تشخیص داده شد ولی **شناسه فایل** پیدا نشد. "
            "لینک مستقیم صفحه فایل را بفرستید."
        )
        return
    if not file_id:
        return

    status = await message.answer("در حال دانلود از درایو…")
    path: Path | None = None
    try:
        timeout = aiohttp.ClientTimeout(total=600, sock_read=120)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            path, filename = await download_public_drive_file(
                session, file_id, _max_bytes()
            )

        await status.edit_text("در حال ارسال در تلگرام…")
        await bot.send_document(
            message.chat.id,
            FSInputFile(path, filename=filename),
            reply_to_message_id=message.message_id,
        )
        await status.delete()
    except asyncio.TimeoutError:
        await status.edit_text("زمان دانلود تمام شد؛ دوباره امتحان کنید.")
    except Exception as e:
        log.exception("download failed")
        await status.edit_text(f"خطا: {e}")
    finally:
        if path is not None:
            path.unlink(missing_ok=True)


def main() -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set")

    bot = Bot(token)
    dp = Dispatcher()
    dp.message.register(cmd_start, CommandStart())
    dp.message.register(cmd_help, Command("help"))
    dp.message.register(
        handle_text,
        F.text & ~F.text.startswith("/"),
    )

    log.info("polling…")
    dp.run_polling(bot)


if __name__ == "__main__":
    main()
