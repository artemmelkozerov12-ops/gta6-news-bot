"""Память бота (state.json, коммитится из GitHub Actions): какие записи разобраны, какие моменты уже отправлены.
Антиповтор: окно не пересекается с отправленным больше чем на 20%, текст не похож (Jaccard по словам > 0.6)."""
from __future__ import annotations

import json
import re
from datetime import timedelta
from pathlib import Path

from .util import ROOT, utcnow

PATH = ROOT / "state.json"


class State:
    def __init__(self, d: dict | None = None):
        d = d or {}
        self.vods: dict = d.get("vods", {})        # id записи → {"done": iso, "sent": n, "checked": n}
        self.used: list[dict] = d.get("used", [])  # [{vod, a, b, words, ts, title}]
        self.daily: dict = d.get("daily", {})      # "2026-11-28" (по Киеву) → сколько нарезок отправлено

    @classmethod
    def load(cls) -> "State":
        return cls(json.loads(PATH.read_text(encoding="utf-8"))) if PATH.exists() and PATH.stat().st_size else cls()

    def save(self) -> None:
        month = (utcnow() - timedelta(days=60)).isoformat()
        self.used = [u for u in self.used if u["ts"] >= month]
        self.daily = dict(sorted(self.daily.items())[-14:])
        PATH.write_text(json.dumps({"vods": self.vods, "used": self.used, "daily": self.daily}, ensure_ascii=False,
                                   indent=1),
                        encoding="utf-8")

    @staticmethod
    def _bag(text: str) -> set[str]:
        return {w for w in re.findall(r"\w+", text.lower()) if len(w) > 2}

    def repeat(self, vod: int, a: float, b: float, text: str) -> str:
        """Почему это повтор ('' — не повтор)."""
        bag = self._bag(text)
        for u in self.used:
            if u["vod"] == vod:
                inter = max(0.0, min(b, u["b"]) - max(a, u["a"]))
                if inter > 0.2 * min(b - a, u["b"] - u["a"]):
                    return f"пересекается с «{u['title'][:40]}»"
                # та же сцена обычно тянется несколько минут: рядом (≤ 8 мин) — повтор
                if abs((a + b) / 2 - (u["a"] + u["b"]) / 2) < 480:
                    return f"та же сцена, что «{u['title'][:40]}» (рядом по времени)"
            ub = self._bag(u.get("words", ""))
            if bag and ub and len(bag & ub) / len(bag | ub) > 0.35:
                return f"текст похож на «{u['title'][:40]}»"
        return ""

    def remember(self, vod: int, a: float, b: float, text: str, title: str) -> None:
        self.used.append({"vod": vod, "a": round(a, 1), "b": round(b, 1), "words": text[:600], "title": title,
                          "ts": utcnow().isoformat()})
