"""Доставка роликов: сразу или утренней пачкой.

Утренний режим (schedule.deliver_at: "07:00"): бот работает ночью и днём, готовые ролики складывает в очередь,
а в 7:00 по Киеву присылает всю пачку на день. Машина GitHub Actions перезапускается каждые ~5,5 ч и всё на ней
стирается, поэтому видео лежат в релизе `queue` этого же репозитория (вкладка Releases), а список — в
state.json → queue. После отправки файлы из релиза удаляются.

Каждое отправленное сообщение запоминается (state.posts → state.recipes): ответив на ролик текстом, пользователь
может попросить правку — см. bot/fix.py."""
from __future__ import annotations

import os
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import telegram
from .state import State
from .util import ROOT, log, push_state, utcnow

TAG = "queue"
QDIR = ROOT / "work" / "queue"


def _now(cfg: dict) -> datetime:
    return datetime.now(ZoneInfo(cfg["schedule"]["tz"]))


def morning(cfg: dict) -> bool:
    """Утренний режим включён и есть где хранить очередь (gh + токен в GitHub Actions)."""
    return bool(cfg["schedule"].get("deliver_at")) and os.getenv("GITHUB_ACTIONS") == "true" \
        and bool(os.getenv("GH_TOKEN")) and shutil.which("gh") is not None


def _gh(*args: str, timeout: int = 900) -> subprocess.CompletedProcess:
    repo = os.getenv("GITHUB_REPOSITORY", "")
    return subprocess.run(["gh", *args, "--repo", repo], capture_output=True, text=True, timeout=timeout)


def _ensure_release() -> bool:
    if _gh("release", "view", TAG).returncode == 0:
        return True
    r = _gh("release", "create", TAG, "--prerelease", "--title", "Очередь роликов на утро",
            "--notes", "Служебный релиз бота: готовые ролики ждут здесь утренней отправки. Не удалять.")
    if r.returncode:
        log(f"   очередь: не смог создать релиз: {r.stderr.strip()[:200]}")
    return r.returncode == 0


def register(state: State, ids: list[int], recipe: dict) -> None:
    """Запомнить, какие сообщения относятся к ролику (ответ на любое из них = правка этого ролика)."""
    pid = f"p{int(utcnow().timestamp() * 1000)}"
    state.recipes[pid] = dict(recipe, ts=utcnow().isoformat(), ids=[i for i in ids if i])
    for i in ids:
        if i:
            state.posts[str(i)] = pid


def send_now(state: State, files: dict, caps: list[str], title: str, recipe: dict, label: str = "") -> bool:
    ids = telegram.album([(files["tiktok"], caps[0]), (files["instagram"], caps[1]), (files["youtube"], caps[2])])
    if not ids:
        telegram.message(f"⚠️ не смог отправить «{title[:60]}»: {telegram.last_error}")
        return False
    ids.append(telegram.posted_buttons(f"{title} {label}".strip()))
    register(state, ids, recipe)
    return True


def ship(state: State, cfg: dict, files: dict, caps: list[str], title: str, recipe: dict, send: bool,
         label: str = "") -> bool:
    """Готовый ролик (3 версии) → в утреннюю очередь или сразу в Telegram. True — ролик не потерян."""
    if not send:
        return True
    if state.flags.get("owe", 0) > 0:  # пользователь просил «пришли N», а готовых не хватило — шлём сразу
        state.flags["owe"] -= 1
        return send_now(state, files, caps, title, recipe, label)
    if morning(cfg) and _ensure_release():
        names = [f.name for f in files.values()]
        r = _gh("release", "upload", TAG, *[str(f) for f in files.values()], "--clobber")
        if r.returncode == 0:
            state.queue.append({"title": title, "label": label, "caps": caps, "files": names,
                                "recipe": recipe, "ts": utcnow().isoformat()})
            log(f"   📥 в очередь на утро ({len(state.queue)} шт.)")
            return True
        log(f"   очередь: не загрузил ({r.stderr.strip()[:200]}) — шлю сразу")
    return send_now(state, files, caps, title, recipe, label)


def due(state: State, cfg: dict) -> bool:
    """Пора присылать утреннюю пачку? (сегодня ещё не присылали и уже после deliver_at)"""
    at = cfg["schedule"].get("deliver_at")
    if not at or not morning(cfg):
        return False
    now = _now(cfg)
    if not state.delivered:  # первый запуск в утреннем режиме: сегодняшнее утро уже прошло
        state.delivered = now.strftime("%Y-%m-%d")
    h, m = (int(x) for x in str(at).split(":"))
    return now.strftime("%Y-%m-%d") != state.delivered and (now.hour, now.minute) >= (h, m)


def _drop(state: State, it: dict) -> None:
    """Убрать ролик из очереди без отправки: файлы из релиза — прочь, момент снова свободен (переделается лучше)."""
    for name in it["files"]:
        _gh("release", "delete-asset", TAG, name, "--yes")
    vod = it["recipe"].get("vod")
    state.used = [u for u in state.used if not (u["title"] == it["title"] and (vod is None or u["vod"] == vod))]
    state.queue.remove(it)


def now_batch(state: State, cfg: dict, n: int, rest: str = "keep") -> int:
    """Прислать n лучших роликов из очереди прямо сейчас (не дожидаясь утра). rest="drop" — остальные выкинуть,
    чтобы бот сделал их заново по новым правилам."""
    score = lambda it: (it["recipe"].get("d") or {}).get("score", 6)
    best = sorted(state.queue, key=score, reverse=True)[:n]
    if rest == "drop":
        for it in [x for x in state.queue if x not in best]:
            _drop(state, it)
        log(f"   очередь: старые ролики выкинуты, переделаю к утру (осталось {len(state.queue)})")
    state.queue = best + [x for x in state.queue if x not in best]
    return deliver(state, cfg, limit=n, header=f"⚡ <b>Ещё {len(best)} нарезки на сегодня</b> — лучшие из готовых.",
                   mark=False)


def deliver(state: State, cfg: dict, limit: int = 0, header: str = "", mark: bool = True) -> int:
    """Прислать очередь (или первые limit). mark — отметить, что утренняя пачка на сегодня прислана.
    → сколько роликов отправлено."""
    day = _now(cfg).strftime("%Y-%m-%d")
    q = list(state.queue)[:limit] if limit else list(state.queue)
    log(f"☀️ отправляю пачку: {len(q)} роликов")
    if not q:
        if mark:
            telegram.message("☀️ Доброе утро! За ночь ни одного годного ролика не набралось — "
                             "пришлю, как только сделаю.")
            state.delivered = day
        return 0
    telegram.message(header or f"☀️ <b>Доброе утро!</b> Ролики на сегодня: <b>{len(q)}</b> "
                     f"(каждый — 3 версии: TikTok, Instagram, YouTube). Выкладывай в течение дня и отмечай кнопками.")
    QDIR.mkdir(parents=True, exist_ok=True)
    sent = 0
    for i, it in enumerate(q, 1):
        for name in it["files"]:
            _gh("release", "download", TAG, "--pattern", name, "--dir", str(QDIR), "--clobber")
        paths = [QDIR / n for n in it["files"]]
        if all(p.exists() for p in paths):
            files = dict(zip(("tiktok", "instagram", "youtube"), paths))
            caps = [f"🗓 <b>{i}/{len(q)}</b>\n{c}" for c in it["caps"]]
            if not send_now(state, files, caps, it["title"], it["recipe"], it.get("label", "")):
                break  # Telegram не принял — оставим в очереди и попробуем позже
            sent += 1
        else:
            log(f"   очередь: нет файлов «{it['title'][:40]}» — пропускаю")
        for name in it["files"]:
            _gh("release", "delete-asset", TAG, name, "--yes")
        for p in paths:
            p.unlink(missing_ok=True)
        state.queue.remove(it)
        state.save()
        push_state()
    if mark and not state.queue:
        state.delivered = day
    state.save()
    push_state()
    return sent


def status(state: State, cfg: dict) -> str:
    at = cfg["schedule"].get("deliver_at")
    if not at or not morning(cfg):
        return "Ролики присылаю сразу, как сделаю."
    return f"В очереди на утро ({at}): <b>{len(state.queue)}</b> из {cfg['schedule']['clips_per_day']}."


def prune(state: State, days: int = 10) -> None:
    """Рецепты для правок храним 10 дней (state.json не должен разрастаться)."""
    old = (utcnow() - timedelta(days=days)).isoformat()
    state.recipes = {k: v for k, v in state.recipes.items() if v.get("ts", "") >= old}
    state.posts = {k: v for k, v in state.posts.items() if v in state.recipes}
    state.bad_prompts = {k: v for k, v in state.bad_prompts.items() if v in state.recipes}
