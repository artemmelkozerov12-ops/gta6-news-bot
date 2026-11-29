"""Отправка в Telegram (без кнопок): альбом из 3 видео — TikTok, Instagram Reels, YouTube Shorts (запикано),
у каждого своя подпись. Текст описания — в <code>, чтобы копировался тапом."""
from __future__ import annotations

import html
import json
import os
from pathlib import Path

import httpx

from .util import log

LIMIT = 49 * 1024 * 1024  # Bot API принимает файлы до 50 МБ


def _api(method: str) -> str:
    return f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/{method}"


def _chat() -> str:
    return os.environ["TELEGRAM_ADMIN_ID"]


def message(text: str) -> None:
    """Сообщение-уведомление. Никогда не роняет бота: не отправилось — только запись в журнал."""
    try:
        r = httpx.post(_api("sendMessage"), data={"chat_id": _chat(), "text": text, "parse_mode": "HTML",
                                                   "disable_web_page_preview": "true"}, timeout=60)
    except Exception as e:
        log(f"Telegram sendMessage: {type(e).__name__}: {e}")
        return
    if r.status_code != 200:
        log(f"Telegram sendMessage: HTTP {r.status_code} {r.text[:200]}")


def video(p: Path, cap: str) -> bool:
    """Одно видео отдельным сообщением (когда альбом целиком тяжелее ~50 МБ)."""
    global last_error
    try:
        with p.open("rb") as fh:
            r = httpx.post(_api("sendVideo"), data={"chat_id": _chat(), "caption": cap[:1024], "parse_mode": "HTML",
                                                    "supports_streaming": "true", "width": 1080, "height": 1920},
                           files={"video": (p.name, fh, "video/mp4")}, timeout=600)
    except Exception as e:
        last_error = f"{type(e).__name__}: {e}"[:200]
        log(f"Telegram sendVideo: {last_error}")
        return False
    if r.status_code != 200:
        last_error = f"HTTP {r.status_code} {r.text[:200]}"
        log(f"Telegram sendVideo: {last_error}")
        return False
    return True


def album(items: list[tuple[Path, str]]) -> bool:
    """items: [(видео, подпись HTML)] — одним сообщением-альбомом. Telegram не принимает запрос больше ~50 МБ,
    поэтому тяжёлый набор уходит тремя отдельными видео подряд."""
    for p, _ in items:
        if p.stat().st_size > LIMIT:
            log(f"   {p.name} больше 50 МБ — Telegram не примет")
            return False
    if sum(p.stat().st_size for p, _ in items) > 45 * 1024 * 1024:
        return all([video(p, cap) for p, cap in items])
    files, media = {}, []
    for i, (p, cap) in enumerate(items):
        files[f"f{i}"] = (p.name, p.open("rb"), "video/mp4")
        media.append({"type": "video", "media": f"attach://f{i}", "caption": cap[:1024], "parse_mode": "HTML",
                      "supports_streaming": True, "width": 1080, "height": 1920})
    global last_error
    try:
        r = httpx.post(_api("sendMediaGroup"), data={"chat_id": _chat(), "media": json.dumps(media)}, files=files,
                       timeout=600)
    except Exception as e:  # обрыв/таймаут/кривой адрес — не роняем весь цикл
        last_error = f"{type(e).__name__}: {e}"[:200]
        log(f"Telegram sendMediaGroup: {last_error}")
        return False
    finally:
        for f in files.values():
            f[1].close()
    if r.status_code != 200:
        last_error = f"HTTP {r.status_code} {r.text[:200]}"
        log(f"Telegram sendMediaGroup: {last_error}")
        return False
    return True


last_error = ""


def hms(t: float) -> str:
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}"


def captions(d: dict, cand: dict, vod: dict, beeps: list, start_abs: float, cfg: dict) -> list[str]:
    e = html.escape
    alt = "\n".join(f"{i}) {e(h)}" for i, h in enumerate(d.get("hooks_alt", [])[:3], 1))
    info = (f"⭐ {d['score']}/10 · {e(d.get('why', ''))}\n"
            f"🎯 {e(cand['source'])}: {e(cand['signal'])}\n"
            f"🕒 в записи {hms(start_abs)} · «{e(vod['title'][:60])}»")
    tiktok = (f"🎵 <b>TikTok</b>\n<code>{e(d['tiktok_desc'])}</code>\n\n"
              f"🪝 Хук: <b>{e(d['caption'])}</b>\nДругие варианты хука:\n{alt}\n\n{info}")
    insta = f"📸 <b>Instagram Reels</b>\n<code>{e(d['tiktok_desc'])}</code>"
    pik = ", ".join(f"{hms(a)[2:]} «{e(w)}»" for a, _, w in beeps[:12]) or "мата не нашёл"
    yt = (f"▶️ <b>YouTube Shorts</b> (запикано)\n<code>{e(d['youtube_title'])}</code>\n\n"
          f"🔇 Пик (проверь на слух, Whisper иногда ошибается): {pik}")
    return [tiktok, insta, yt]
