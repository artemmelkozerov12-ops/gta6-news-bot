"""Отправка в Telegram: альбом из 3 видео — TikTok, Instagram Reels, YouTube Shorts (запикано), у каждого своя
подпись (описание — в <code>, копируется тапом). Под альбомом — сообщение с кнопками «куда выложено»: нажал —
кнопка становится ✅. Отметки живут прямо в кнопках сообщения, в state.json их хранить не нужно."""
from __future__ import annotations

import html
import json
import os
import threading
import time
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
    global last_id
    last_id = r.json().get("result", {}).get("message_id", 0)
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
    global last_id
    res = r.json().get("result") or [{}]
    last_id = res[-1].get("message_id", 0)
    return True


last_error = ""
last_id = 0  # id последнего отправленного видео — под ним кнопки «выложено»

# ---------- кнопки «куда выложено» ----------
PLACES = (("t", "TikTok"), ("i", "Instagram"), ("y", "YouTube"))
OFF, ON = "⬜", "✅"


def _kb(done: set[str]) -> dict:
    row = [{"text": f"{ON if k in done else OFF} {name}", "callback_data": f"posted:{k}"} for k, name in PLACES]
    return {"inline_keyboard": [row]}


def _status(title: str, done: set[str]) -> str:
    if len(done) == len(PLACES):
        return f"✅ <b>Выложено везде</b> · {title}"
    return f"📌 <b>Куда выложено?</b> · {title}\nНажми, когда выложишь — отмечу ✅"


def posted_buttons(title: str) -> None:
    """Под только что отправленным альбомом — сообщение с кнопками TikTok / Instagram / YouTube."""
    data = {"chat_id": _chat(), "text": _status(html.escape(title[:70]), set()), "parse_mode": "HTML",
            "reply_markup": json.dumps(_kb(set()))}
    if last_id:
        data["reply_parameters"] = json.dumps({"message_id": last_id, "allow_sending_without_reply": True})
    try:
        r = httpx.post(_api("sendMessage"), data=data, timeout=60)
        if r.status_code != 200:
            log(f"Telegram кнопки: HTTP {r.status_code} {r.text[:200]}")
    except Exception as e:
        log(f"Telegram кнопки: {type(e).__name__}: {e}")


def _on_press(q: dict) -> None:
    """Нажатие кнопки: переключить ✅/⬜ (повторное нажатие снимает отметку) и обновить сообщение."""
    msg, key = q.get("message") or {}, str(q.get("data", "")).split(":")[-1]
    ok_user = str((q.get("from") or {}).get("id")) == _chat()
    done = set()
    for b in ((msg.get("reply_markup") or {}).get("inline_keyboard") or [[]])[0]:
        if b.get("text", "").startswith(ON):
            done.add(b.get("callback_data", "").split(":")[-1])
    note = "Это не твой бот 🙂"
    if ok_user and msg:
        done ^= {key}
        title = msg.get("text", "").split("·", 1)[-1].split("\n")[0].strip()
        httpx.post(_api("editMessageText"), data={
            "chat_id": msg["chat"]["id"], "message_id": msg["message_id"], "parse_mode": "HTML",
            "text": _status(html.escape(title), done), "reply_markup": json.dumps(_kb(done))}, timeout=30)
        name = dict(PLACES).get(key, "")
        note = f"{name}: выложено ✅" if key in done else f"{name}: отметку снял"
    httpx.post(_api("answerCallbackQuery"), data={"callback_query_id": q["id"], "text": note}, timeout=30)


def _poll() -> None:
    offset, warned = 0, False
    while True:
        try:
            r = httpx.post(_api("getUpdates"), data={"offset": offset, "timeout": 50,
                                                     "allowed_updates": json.dumps(["callback_query"])}, timeout=70)
            if r.status_code == 409:  # стоит вебхук или токен слушает кто-то ещё
                if not warned:
                    log("Telegram: кнопки не слушаю — токен уже слушает другой процесс или вебхук (409)")
                    warned = True
                time.sleep(120)
                continue
            for u in r.json().get("result", []):
                offset = u["update_id"] + 1
                if u.get("callback_query"):
                    try:
                        _on_press(u["callback_query"])
                    except Exception as e:
                        log(f"Telegram кнопка: {type(e).__name__}: {e}")
        except Exception as e:
            log(f"Telegram getUpdates: {type(e).__name__}: {e}")
            time.sleep(15)


def listen_buttons() -> None:
    """Слушать нажатия кнопок в фоне, пока бот работает (между запусками Telegram копит нажатия до 24 ч)."""
    threading.Thread(target=_poll, daemon=True, name="buttons").start()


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
