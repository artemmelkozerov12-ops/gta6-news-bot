"""Вкус автора канала: бот учится на оценках.

- «✅ Выложено» — ролик понравился (его выложили);
- «👎 Плохо» + комментарий «почему» — не понравился (ролик удаляется из чата, но остаётся в базе).

Каждая оценка — запись в state.feedback (что за ролик: хук, о чём, кадр, длина, оценка Gemini + комментарий).
После новых оценок Gemini перечитывает базу и пишет короткие правила вкуса (state.taste). Эти правила
добавляются в подсказки выбора момента (judge) и проверки готового ролика (review) — бот делает больше того,
что нравится, и не повторяет ошибок."""
from __future__ import annotations

import json
import time

from .brain import Brain
from .state import State
from .util import log, utcnow

TASTE = {"type": "object", "properties": {"rules": {"type": "string"}}, "required": ["rules"]}
_last_update = 0.0


def card(rec: dict) -> dict:
    """Короткое описание ролика для базы вкуса (без лишнего — state.json не должен пухнуть)."""
    if rec.get("type") == "comp":
        return {"type": "подборка", "title": rec.get("title", ""),
                "moments": [f"{b.get('who', '')}: {b.get('what', '')}" for b in rec.get("sel", [])][:7]}
    d = rec.get("d") or {}
    out = {"type": "история", "hook": d.get("caption", ""), "about": d.get("why", ""), "score": d.get("score")}
    if d.get("framing"):  # у старых роликов кадр не записан — не выдумываем
        out["framing"] = d["framing"].get("mode")
    return out


def add(state: State, pid: str, verdict: str, comment: str = "") -> None:
    """verdict: "good" (выложил) или "bad" (плохо). Одна запись на ролик — новая оценка заменяет старую."""
    rec = state.recipes.get(pid)
    if not rec:
        return
    state.feedback = [f for f in state.feedback if f.get("pid") != pid]
    state.feedback.append({"pid": pid, "verdict": verdict, "comment": comment[:300], "clip": card(rec),
                           "ts": utcnow().isoformat()})
    state.feedback = state.feedback[-300:]
    state.flags["taste_dirty"] = True
    log(f"🧠 оценка: {'👍' if verdict == 'good' else '👎'} «{card(rec).get('hook') or card(rec).get('title')}»"
        + (f" — {comment[:80]}" if comment else ""))


def remove(state: State, pid: str, verdict: str) -> None:
    """Сняли отметку «Выложено» — оценку убираем."""
    before = len(state.feedback)
    state.feedback = [f for f in state.feedback if not (f.get("pid") == pid and f.get("verdict") == verdict)]
    if len(state.feedback) != before:
        state.flags["taste_dirty"] = True


def update(state: State, cfg: dict, brain: Brain, force: bool = False) -> bool:
    """Пересобрать правила вкуса, если были новые оценки (не чаще раза в 15 минут)."""
    global _last_update
    if not state.flags.get("taste_dirty") or (not force and time.monotonic() - _last_update < 900):
        return False
    good = [f for f in state.feedback if f["verdict"] == "good"][-40:]
    bad = [f for f in state.feedback if f["verdict"] == "bad"][-40:]
    if not good and not bad:
        return False
    _last_update = time.monotonic()
    user = ("ПОНРАВИЛИСЬ (автор выложил):\n" + json.dumps([f["clip"] for f in good], ensure_ascii=False) +
            "\n\nНЕ ПОНРАВИЛИСЬ (автор нажал «плохо», в comment — почему):\n" +
            json.dumps([dict(f["clip"], comment=f["comment"]) for f in bad], ensure_ascii=False) +
            f"\n\nПрошлые правила (уточни, не теряй важное):\n{state.taste or '(пока нет)'}")
    r = brain.ask_text(cfg["taste_prompt"], user, TASTE)
    if not r or not str(r.get("rules", "")).strip():
        return False
    state.taste = str(r["rules"]).strip()[:1500]
    state.flags["taste_dirty"] = False
    log(f"🧠 вкус обновлён ({len(good)} 👍 / {len(bad)} 👎):\n{state.taste}")
    return True
