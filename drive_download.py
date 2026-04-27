"""دانلود فایل‌های لینک‌دار گوگل درایو بدون OAuth (فقط لینک عمومی / هر کسی با لینک)."""

from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, urlparse

import aiohttp

# الگوهای شناسه فایل از URL
_FILE_IN_PATH = re.compile(r"/file/d/([a-zA-Z0-9_-]+)")
_ID_QUERY = re.compile(r"[?&#]id=([a-zA-Z0-9_-]+)")
_OPEN_ID = re.compile(r"/open\?id=([a-zA-Z0-9_-]+)")


def extract_drive_file_id(text: str) -> Optional[str]:
    """از متن یا URL، شناسه فایل درایو را برمی‌گرداند (پوشه پشتیبانی نمی‌شود)."""
    t = text.strip()
    m = _FILE_IN_PATH.search(t)
    if m:
        return m.group(1)
    m = _OPEN_ID.search(t)
    if m:
        return m.group(1)
    parsed = urlparse(t)
    qs = parse_qs(parsed.query)
    if "id" in qs and qs["id"]:
        return qs["id"][0]
    m = _ID_QUERY.search(t)
    if m:
        return m.group(1)
    # گاهی فقط خود id کپی می‌شود
    if re.fullmatch(r"[a-zA-Z0-9_-]{10,}", t):
        return t
    return None


def _confirm_token(html: str) -> Optional[str]:
    m = re.search(r"confirm=([0-9A-Za-z_]+)", html)
    return m.group(1) if m else None


async def download_public_drive_file(
    session: aiohttp.ClientSession,
    file_id: str,
    max_bytes: int,
) -> tuple[Path, str]:
    """
    فایل را در یک فایل موقت ذخیره می‌کند.
    برمی‌گرداند: (مسیر فایل، نام پیشنهادی برای ارسال در تلگرام)
    """
    base = f"https://drive.google.com/uc?export=download&id={file_id}"
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".bin")
    tmp_path = Path(tmp.name)
    tmp.close()
    suggested_name = f"drive_{file_id}"

    try:
        written = 0
        url = base

        async with session.get(url, allow_redirects=True) as resp:
            if resp.status != 200:
                raise RuntimeError(f"HTTP {resp.status}")

            ctype = (resp.headers.get("Content-Type") or "").lower()
            cd = resp.headers.get("Content-Disposition") or ""

            # صفحه تأیید ویروس اسکن برای فایل‌های بزرگ
            if "text/html" in ctype:
                text = await resp.text(encoding="utf-8", errors="replace")
                token = _confirm_token(text)
                if not token:
                    raise RuntimeError(
                        "پاسخ درایو HTML بود و توکن تأیید پیدا نشد؛ "
                        "لینک را «هر کسی با لینک» کنید یا فایل خیلی بزرگ/محدود است."
                    )
                url = f"{base}&confirm={token}"
                async with session.get(url, allow_redirects=True) as resp2:
                    if resp2.status != 200:
                        raise RuntimeError(f"HTTP {resp2.status} (بعد از confirm)")
                    cd = resp2.headers.get("Content-Disposition") or ""
                    fname = _filename_from_content_disposition(cd)
                    if fname:
                        suggested_name = fname
                    written = await _stream_to_file_limited(
                        resp2, tmp_path, max_bytes
                    )
            else:
                fname = _filename_from_content_disposition(cd)
                if fname:
                    suggested_name = fname
                written = await _stream_to_file_limited(resp, tmp_path, max_bytes)

        if written == 0:
            raise RuntimeError("فایل خالی بود یا دانلود کامل نشد.")

        return tmp_path, suggested_name
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _filename_from_content_disposition(cd: str) -> Optional[str]:
    # filename*=UTF-8''encoded  یا filename="..."
    m = re.search(r"filename\*=UTF-8''([^;\s]+)", cd, re.I)
    if m:
        from urllib.parse import unquote

        return unquote(m.group(1))
    m = re.search(r'filename="([^"]+)"', cd)
    if m:
        return m.group(1)
    m = re.search(r"filename=([^;\s]+)", cd, re.I)
    if m:
        return m.group(1).strip('"')
    return None


async def _stream_to_file_limited(
    response: aiohttp.ClientResponse,
    path: Path,
    max_bytes: int,
) -> int:
    written = 0
    with path.open("wb") as f:
        async for chunk in response.content.iter_chunked(256 * 1024):
            if not chunk:
                continue
            written += len(chunk)
            if written > max_bytes:
                raise RuntimeError(
                    f"حجم بیش از حد مجاز ({max_bytes // (1024 * 1024)} مگابایت)."
                )
            f.write(chunk)
    return written
