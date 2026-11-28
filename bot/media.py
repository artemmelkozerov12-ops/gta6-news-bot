"""ffmpeg и звук: путь к ffmpeg, длительность, звук в numpy, громкость всей записи по секундам."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np


def _ffmpeg() -> str:
    """Системный ffmpeg (в GitHub Actions есть), иначе — из пакета imageio-ffmpeg (локально на Windows)."""
    p = shutil.which("ffmpeg")
    if p:
        return p
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


FF = _ffmpeg()


def duration(path: Path) -> float:
    r = subprocess.run([FF, "-hide_banner", "-i", str(path)], capture_output=True, text=True, errors="replace")
    for line in r.stderr.splitlines():
        if "Duration:" in line:
            h, m, s = line.split("Duration:")[1].split(",")[0].strip().split(":")
            return int(h) * 3600 + int(m) * 60 + float(s)
    raise RuntimeError(f"не узнал длительность {path.name}")


def audio16k(path: Path, a: float | None = None, b: float | None = None) -> np.ndarray:
    """Моно 16 кГц float32 (для Whisper). PyAV не используем — с ним бывают сбои."""
    cmd = [FF, "-nostdin", "-v", "error"]
    if a is not None:
        cmd += ["-ss", f"{a:.2f}"]
    cmd += ["-i", str(path)]
    if b is not None:
        cmd += ["-t", f"{b - (a or 0):.2f}"]
    raw = subprocess.run(cmd + ["-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def loudness_track(url: str, timeout: int = 3600) -> np.ndarray:
    """Громкость всей записи по секундам (RMS, дБ). Качаем самый лёгкий поток (160p) и читаем звук потоком,
    не держа весь стрим в памяти."""
    sr = 8000
    p = subprocess.Popen([FF, "-nostdin", "-v", "error", "-i", url, "-vn", "-ac", "1", "-ar", str(sr),
                          "-f", "s16le", "-"], stdout=subprocess.PIPE)
    out = []
    buf = b""
    assert p.stdout is not None
    while True:
        chunk = p.stdout.read(sr * 2 * 60)
        if not chunk:
            break
        buf += chunk
        n = len(buf) // (sr * 2)
        if n:
            x = np.frombuffer(buf[:n * sr * 2], dtype=np.int16).astype(np.float32).reshape(n, sr)
            out.extend(20 * np.log10(np.sqrt((x ** 2).mean(axis=1)) + 1.0))
            buf = buf[n * sr * 2:]
    p.wait(timeout=timeout)
    return np.array(out, dtype=np.float32)
