"""Карта горячих моментов записи по 10-секундным корзинам:
- клипы зрителей, сделанные во время эфира (самый сильный сигнал, есть у свежих записей);
- чат: всплеск сообщений и особенно «смеха» (ахах, 😂, лол, ор…) — есть у любой записи за месяц;
- громкость: крик/смех громче фона этой части стрима.
Чат и клипы чуть ЗАПАЗДЫВАЮТ за моментом (люди реагируют после), поэтому окно берём с запасом назад —
чтобы в него попала завязка истории."""
from __future__ import annotations

import numpy as np


def _z(x: np.ndarray, win: int = 30) -> np.ndarray:
    """Насколько значение выше «фона» вокруг (скользящая медиана ±win корзин), в стандартных отклонениях."""
    if not len(x):
        return x
    pad = np.pad(x, (win, win), mode="edge")
    base = np.array([np.median(pad[i:i + 2 * win + 1]) for i in range(len(x))])
    spread = np.std(x) + 1e-6
    return (x - base) / spread


def heat(vod: dict, clips: list[dict], db: np.ndarray, msgs: np.ndarray, laugh: np.ndarray) -> np.ndarray:
    n = int(vod["duration"] // 10) + 1
    h = np.zeros(n, np.float32)
    if len(db):
        loud = db[: len(db) // 10 * 10].reshape(-1, 10).max(axis=1)
        h[: len(loud)] += 0.7 * np.clip(_z(loud), 0, None)[:n]
    if msgs.sum() > 20:
        h += 1.0 * np.clip(_z(np.convolve(msgs, [0.5, 1, 0.5], "same")), 0, None)[:n]
    if laugh.sum() > 5:
        h += 1.8 * np.clip(_z(np.convolve(laugh, [0.5, 1, 0.5], "same")), 0, None)[:n]
    for c in clips:  # каждый клип зрителя — голос за момент (больше просмотров — весомее)
        i0, i1 = int(c["start"] // 10), int(c["end"] // 10) + 1
        h[max(0, i0):min(n, i1)] += 0.8 + 0.4 * np.log1p(c.get("views", 0))
    h[:6] = 0      # заставка, «всем привет»
    h[-6:] = 0
    return h


def candidates(vod: dict, clips: list[dict], db: np.ndarray, msgs: np.ndarray, laugh: np.ndarray,
               cfg: dict) -> list[dict]:
    """Окна для просмотра Gemini: {a, b, source, signal}, самые горячие первыми."""
    m = cfg["moments"]
    h = heat(vod, clips, db, msgs, laugh)
    out: list[dict] = []
    gap = int(m["min_gap"] // 10)
    for i in np.argsort(-h):
        if h[i] <= 1.0 or len(out) >= m["max_candidates"]:
            break
        if any(abs(i - c["peak"] // 10) < gap for c in out):
            continue
        t = i * 10 + 5
        a = max(0.0, t - m["window"] * m["before"])
        b = min(vod["duration"], a + m["window"])
        why = []
        nc = sum(1 for c in clips if c["start"] - 30 <= t <= c["end"] + 30)
        if nc:
            why.append(f"клипов зрителей: {nc}")
        if laugh[i] or msgs[i]:
            why.append(f"чат: {int(msgs[max(0, i - 1):i + 2].sum())} сообщ., смех {int(laugh[max(0, i - 1):i + 2].sum())}")
        out.append({"a": a, "b": b, "peak": float(t), "score": float(h[i]),
                    "source": "горячий момент", "signal": ", ".join(why) or "всплеск звука"})
    return out
