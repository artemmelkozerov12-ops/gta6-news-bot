"""Kalatay Clips Bot: записи стримов на Kick → лучшие моменты → готовые нарезки в Telegram. Постоянный поток:
10 нарезок в день, сначала из новых записей, потом из старых (Kick отдаёт записи за ~месяц), с одной — не больше 5.

Запуск:
  python -m bot.main                  — как в GitHub Actions: работает ~5,5 ч, потом перезапуск
  python -m bot.main --vod ID --max 3 --no-send   — проверка на одной записи: ролики в out/, в Telegram не шлёт
Переменные: TELEGRAM_BOT_TOKEN, TELEGRAM_ADMIN_ID, GEMINI_API_KEY (+GEMINI_API_KEY_2), LISTEN_MINUTES."""
from __future__ import annotations

import argparse
import html
import json
import os
import shutil
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

from . import edit, kick, moments, telegram, transcribe
from .brain import Brain
from .media import loudness_track
from .state import State
from .util import ROOT, Http, load_config, load_dotenv, log, push_state, utcnow

WORK, OUT = ROOT / "work", ROOT / "out"


def today(cfg: dict) -> str:
    return datetime.now(ZoneInfo(cfg["schedule"]["tz"])).strftime("%Y-%m-%d")


def signals(vod: dict, http: Http, cfg: dict) -> list[dict]:
    """Карта горячих моментов записи → кандидаты (запоминаются в state.json — следующий запуск не пересчитывает)."""
    t0 = time.monotonic()
    clips = kick.live_clips(http, cfg["channel"]["slug"], vod)
    log(f"   клипов зрителей во время эфира: {len(clips)}")
    db = loudness_track(kick.playlist(vod, "160p30"))
    log(f"   громкость: {len(db) / 3600:.1f} ч")
    msgs, laugh = kick.chat_track(vod, cfg["moments"]["chat_step"])
    log(f"   чат: {int(msgs.sum())} сообщений, «смех»: {int(laugh.sum())} ({(time.monotonic() - t0) / 60:.1f} мин на сигналы)")
    return moments.candidates(vod, clips, db, msgs, laugh, cfg)


def judge(vod: dict, c: dict, brain: Brain, cfg: dict) -> tuple[dict | None, list, Path | None]:
    """Кусок 1080p → Whisper → Gemini смотрит. → (решение, слова, файл куска). Решение кэшируется."""
    src = WORK / f"{vod['id']}_{int(c['a'])}.mp4"
    kick.cut(vod, c["a"], c["b"], src)
    cache = src.with_suffix(".judge.json")
    if cache.exists():
        saved = json.loads(cache.read_text(encoding="utf-8"))
        return saved["d"], [tuple(w) for w in saved["words"]], src
    t0 = time.monotonic()
    words = transcribe.words(src, cfg)
    t1 = time.monotonic()
    prx = edit.proxy(src, WORK / f"{src.stem}_360.mp4")
    d = brain.judge(prx, transcribe.as_text(words), edit.duration(src))
    prx.unlink(missing_ok=True)
    log(f"   (Whisper {t1 - t0:.0f} с, Gemini {time.monotonic() - t1:.0f} с)")
    if d is not None:
        cache.write_text(json.dumps({"words": words, "d": d}, ensure_ascii=False), encoding="utf-8")
    return d, words, src


def make(vod: dict, c: dict, d: dict, words: list, src: Path, brain: Brain, state: State, cfg: dict,
         n: int) -> dict | None:
    """План → монтаж → проверка готового ролика глазами зрителя → 3 версии с баннерами. None — не годится."""
    s = cfg["schedule"]
    p = edit.plan(d, words, cfg, edit.duration(src))
    if not p:
        log("   ⏭ не собрать 15–25 с из выбранных отрезков")
        return None
    segs = edit._segments(p)
    a_abs, b_abs = c["a"] + p["story"][0][0], c["a"] + p["story"][-1][1]
    text = " ".join(w for w, ws, _ in words if any(a - 0.1 <= ws <= b for a, b in segs))
    why = state.repeat(vod["id"], a_abs, b_abs, text)
    if why:
        log(f"   ⏭ повтор: {why}")
        return None
    base = f"{vod['start']:%m%d}_{int(c['a'])}"
    main = edit.render(src, p, d["caption"].upper(), WORK / f"{base}_main.mp4", cfg)
    # проверка: понятно ли без контекста, есть ли завязка и развязка
    prx = edit.proxy(main, WORK / f"{base}_main_360.mp4")
    rv = brain.review(prx)
    prx.unlink(missing_ok=True)
    if rv:
        ok = rv["clear"] and rv["has_setup"] and rv["has_punch"] and rv["ends_well"] and rv["score"] >= s["min_review"]
        log(f"   👀 проверка зрителем: {rv['score']}/10, понятно={rv['clear']}, завязка={rv['has_setup']}, "
            f"развязка={rv['has_punch']}, концовка={rv['ends_well']} — {rv['problem'][:90]}")
        if not ok:
            main.unlink(missing_ok=True)
            return None
    # пик мата — точным Whisper и только по кускам, что вошли в ролик
    exact = transcribe.words(src, cfg, "exact", a=max(0.0, min(x for x, _ in segs) - 0.5),
                             b=max(y for _, y in segs) + 0.5)
    beeps = edit.bleeps(p, exact, cfg)
    b = cfg["banners"]
    files = {
        "tiktok": edit.banner(main, ROOT / b["tiktok"], OUT / f"{base}_tiktok.mp4", cfg),
        "instagram": edit.banner(main, ROOT / b["instagram"], OUT / f"{base}_instagram.mp4", cfg),
        "youtube": edit.banner(main, ROOT / b["youtube"], OUT / f"{base}_youtube.mp4", cfg, beeps=beeps),
    }
    main.unlink(missing_ok=True)
    return {"files": files, "beeps": beeps, "a_abs": a_abs, "b_abs": b_abs, "text": text, "review": rv}


def process(vod: dict, http: Http, brain: Brain, state: State, cfg: dict, quota: int, send: bool) -> tuple[int, bool]:
    """Разобрать запись (с того места, где остановились), сделать до quota нарезок.
    → (сколько сделано, все модели Gemini устали)."""
    key = str(vod["id"])
    st = state.vods.setdefault(key, {"title": vod["title"][:80], "next": 0, "sent": 0, "done": False})
    per_vod = int(cfg["schedule"]["per_vod"])
    log(f"🎬 «{vod['title'][:70]}» ({vod['start']:%d.%m}, {vod['duration'] / 3600:.1f} ч) — уже сделано {st['sent']}")
    WORK.mkdir(exist_ok=True)
    OUT.mkdir(exist_ok=True)
    if "cands" not in st:
        st["cands"] = signals(vod, http, cfg)
        state.save()
    cands = st["cands"]
    made = 0
    while st["next"] < len(cands) and made < quota and st["sent"] < per_vod:
        c = cands[st["next"]]
        log(f"🔎 [{st['next'] + 1}/{len(cands)}] {telegram.hms(c['a'])}–{telegram.hms(c['b'])} ({c['signal']})")
        try:
            d, words, src = judge(vod, c, brain, cfg)
        except PermissionError as e:
            telegram.message(f"⚠️ {e}: «{vod['title'][:60]}»") if send else None
            st["done"] = True
            break
        except Exception as e:
            log(f"   ⏭ не скачал/не разобрал: {e}")
            st["next"] += 1
            continue
        if d is None:
            log("   ⛔ все модели Gemini отдыхают — продолжу позже")
            if send and not getattr(brain, "warned", False):
                brain.warned = True
                telegram.message("⛔ все модели Gemini упёрлись в лимиты — продолжу, когда отдохнут")
            state.save()
            return made, True
        st["next"] += 1
        log(f"   → {d['score']}/10 [{d['model']}] «{d['caption']}» — {d['why'][:110]}")
        if d["ok"] and d["score"] >= cfg["schedule"]["min_score"]:
            try:
                r = make(vod, c, d, words, src, brain, state, cfg, st["sent"] + 1)
            except Exception as e:
                log(f"   ⚠️ монтаж не удался: {e}")
                if send:
                    telegram.message(f"⚠️ монтаж не удался ({type(e).__name__}): {html.escape(str(e)[:300])}")
                r = None
            if r:
                caps = telegram.captions(d, c, vod, r["beeps"], r["a_abs"], cfg)
                f = r["files"]
                ok = telegram.album([(f["tiktok"], caps[0]), (f["instagram"], caps[1]), (f["youtube"], caps[2])]) \
                    if send else True
                if not ok:
                    log("   ⚠️ Telegram не принял альбом")
                    telegram.message(f"⚠️ не смог отправить альбом «{html.escape(d['caption'][:60])}»: "
                                     f"{html.escape(telegram.last_error)}")
                if ok:
                    made += 1
                    st["sent"] += 1
                    state.daily[today(cfg)] = state.daily.get(today(cfg), 0) + 1
                    state.remember(vod["id"], r["a_abs"], r["b_abs"], r["text"], d["caption"])
                    log(f"   ✅ {'отправлено' if send else 'готово (в Telegram не шлю)'}: «{d['caption']}»")
                    if send:
                        for x in f.values():
                            x.unlink(missing_ok=True)
        src.unlink(missing_ok=True)
        state.save()
    if st["next"] >= len(cands) or st["sent"] >= per_vod:
        st["done"] = True
        log(f"   запись разобрана: нарезок {st['sent']}")
    state.save()
    return made, False


def rotation(todo: list[dict], state: State, cfg: dict) -> list[dict]:
    """Порядок записей для СЛЕДУЮЩЕЙ нарезки. Чередуем: новый стрим → другой → новый → ещё старее → новый → ...
    (подряд с одного стрима TikTok считает неуникальным). Один день = один стрим, даже если запись из кусков.
    Старые идём от свежих к старым; дни последних N нарезок — в конец очереди."""
    if not todo:
        return []
    s = cfg["schedule"]
    day = {v["id"]: v["start"].date() for v in todo}
    newest = max(day.values())
    new = [v for v in todo if day[v["id"]] == newest]
    recent = [u["vod"] for u in state.used[-int(s.get("rotate", 6)):]]
    busy = {day[i] for i in recent if i in day} | {newest}
    first, last = [], []
    for v in sorted((v for v in todo if day[v["id"]] != newest), key=lambda v: v["start"], reverse=True):
        (last if day[v["id"]] in busy else first).append(v)
        busy.add(day[v["id"]])
    last_was_new = bool(state.used) and day.get(state.used[-1]["vod"]) == newest
    return first + new + last if last_was_new else new + first + last


def run() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vod", type=int, help="разобрать конкретную запись (id)")
    ap.add_argument("--max", type=int, help="сколько нарезок сделать")
    ap.add_argument("--no-send", action="store_true", help="не слать в Telegram, только файлы в out/")
    args = ap.parse_args()
    load_dotenv()
    cfg = load_config()
    http = Http(cfg)
    state = State.load()
    brain = Brain(cfg)
    s = cfg["schedule"]
    send = not args.no_send

    if args.vod:
        vod = next(v for v in kick.vods(http, cfg["channel"]["slug"]) if v["id"] == args.vod)
        state.vods.pop(str(vod["id"]), None)
        process(vod, http, brain, state, cfg, args.max or int(s["per_vod"]), send)
        return 0

    listen = float(os.getenv("LISTEN_MINUTES") or 330)
    deadline = time.monotonic() + listen * 60
    while time.monotonic() < deadline - 30 * 60:
        left = int(s["clips_per_day"]) - state.daily.get(today(cfg), 0)
        if left <= 0:
            log(f"на сегодня {s['clips_per_day']} нарезок есть — жду следующего дня")
        else:
            try:
                todo = [v for v in kick.vods(http, cfg["channel"]["slug"])
                        if not state.vods.get(str(v["id"]), {}).get("done")]
                if not todo:
                    log("все записи разобраны — жду новый стрим")
                tired = False
                while left > 0 and not tired and time.monotonic() < deadline - 30 * 60:
                    made = 0
                    for vod in rotation(todo, state, cfg):  # после каждой нарезки — порядок заново
                        made, tired = process(vod, http, brain, state, cfg, 1, send)
                        push_state()
                        for f in WORK.glob(f"{vod['id']}_*.mp4"):
                            f.unlink(missing_ok=True)
                        if made or tired or time.monotonic() > deadline - 30 * 60:
                            break
                    if not made:
                        break  # прошли все записи — ничего годного; ждём новый стрим
                    left -= made
                    todo = [v for v in todo if not state.vods.get(str(v["id"]), {}).get("done")]
            except Exception as e:
                log(f"⚠️ ошибка цикла: {type(e).__name__}: {e}")
                if send:
                    telegram.message(f"⚠️ ошибка бота ({type(e).__name__}): {html.escape(str(e)[:300])}")
        state.save()
        push_state()
        if time.monotonic() + s["check_minutes"] * 60 > deadline - 30 * 60:
            break
        time.sleep(s["check_minutes"] * 60)
    state.save()
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
