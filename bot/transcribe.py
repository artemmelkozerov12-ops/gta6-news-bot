"""Whisper (faster-whisper): слова с таймкодами.
- fast: модель для отбора кандидатов (быстрая — их много), слова нужны Gemini и для резов по паузам;
- exact: точная модель только для готового ролика — от неё зависит пик мата в версии для YouTube."""
from __future__ import annotations

from pathlib import Path

from .media import audio16k
from .util import log

PROMPT = ("Стрім, розмовна українська і російська, суржик, багато мату: бля, блять, блядь, нахуй, нахуя, похуй, "
          "хуйня, охуеть, ахуеть, нихуя, пиздець, пизда, спиздил, заебал, ебать, ёбаный, долбоёб, сука, сучара, мудак, "
          "гандон, підар, їбать, хуйло, Рево.")
_models: dict = {}


def model(cfg: dict, kind: str):
    w = cfg["whisper"]
    name = w["fast_model"] if kind == "fast" else w["exact_model"]
    if name not in _models:
        from faster_whisper import WhisperModel

        log(f"Whisper: загружаю модель {name}")
        _models[name] = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=int(w["threads"]))
    return _models[name]


def words(path: Path, cfg: dict, kind: str = "fast", a: float | None = None,
          b: float | None = None) -> list[tuple[str, float, float]]:
    """[(слово, начало, конец)] от начала файла (или от a, если задан кусок a..b — тогда время сдвигается на a)."""
    au = audio16k(path, a, b)
    if not len(au):
        return []
    beam = int(cfg["whisper"]["fast_beam"] if kind == "fast" else 5)
    m = model(cfg, kind)
    seg, info = m.transcribe(au, word_timestamps=True, beam_size=beam, initial_prompt=PROMPT,
                             vad_filter=kind == "fast", condition_on_previous_text=False)
    if info.language not in ("uk", "ru"):  # 30.11: язык определился как иврит → расшифровка-мусор
        probs = dict(info.all_language_probs or [])
        lang = "ru" if probs.get("ru", 0) > probs.get("uk", 0) else "uk"
        log(f"   Whisper: язык «{info.language}» — расшифровываю как {lang}")
        seg, _ = m.transcribe(au, word_timestamps=True, beam_size=beam, initial_prompt=PROMPT, language=lang,
                              vad_filter=kind == "fast", condition_on_previous_text=False)
    off = a or 0.0
    return [(w.word.strip(), round(w.start + off, 2), round(w.end + off, 2))
            for s in seg for w in s.words if w.word.strip()]


def as_text(ws: list[tuple[str, float, float]]) -> str:
    return " ".join(f"{w}@{a:.1f}" for w, a, _ in ws)
