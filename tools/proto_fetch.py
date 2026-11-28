"""Прототип, шаг 1: найти момент по клипам зрителей и скачать кусок записи стрима (1080p) + расшифровка Whisper.
python tools/proto_fetch.py [номер клипа в топе]"""
import json, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path

import httpx
import imageio_ffmpeg
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work"
WORK.mkdir(exist_ok=True)
FF = imageio_ffmpeg.get_ffmpeg_exe()
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36",
      "Accept": "application/json"}
CH = "kalatay3"


def ts(s: str) -> datetime:
    s = s.replace("Z", "+00:00").replace(" ", "T")
    d = datetime.fromisoformat(s[:19])
    return d.replace(tzinfo=timezone.utc)


vods = httpx.get(f"https://kick.com/api/v2/channels/{CH}/videos", headers=UA, timeout=30).json()
clips = httpx.get(f"https://kick.com/api/v2/channels/{CH}/clips", params={"sort": "view", "time": "week"},
                  headers=UA, timeout=30).json()["clips"]
by_id = {v["id"]: v for v in vods}
n = int(sys.argv[1]) if len(sys.argv) > 1 else 0
def live_end(c):
    """Клип сделан во время эфира → его конец ≈ момент создания. Клип из записи (после эфира) → None."""
    v = by_id.get(int(c["livestream_id"]))
    if not v:
        return None
    e = (ts(c["created_at"]) - ts(v["start_time"])).total_seconds()
    return e if c["duration"] <= e <= v["duration"] / 1000 else None


good = [c for c in clips if c["duration"] <= 90 and live_end(c)]
print("клипов во время эфира:", len(good), "из", len(clips))
c = good[n]
v = by_id[int(c["livestream_id"])]
end = live_end(c)
start = end - c["duration"]
print(f"клип «{c['title']}» {c['views']} просм., {c['duration']} с → в записи {start/60:.1f}–{end/60:.1f} мин")
a, b = max(0, start - 20), end + 10
base = v["source"].rsplit("/", 1)[0]
src = WORK / f"src_{c['id']}.mp4"
if not src.exists():
    subprocess.run([FF, "-v", "error", "-y", "-ss", f"{a:.2f}", "-i", f"{base}/1080p60/playlist.m3u8", "-t", f"{b - a:.2f}",
                    "-c", "copy", str(src)], check=True)
print("скачано:", src.name, round(src.stat().st_size / 1e6, 1), "МБ")

# Whisper по куску (слова с таймкодами)
from faster_whisper import WhisperModel

raw = subprocess.run([FF, "-v", "error", "-i", str(src), "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                     capture_output=True).stdout
au = np.frombuffer(raw, dtype=np.float32)
m = WhisperModel("medium", device="cpu", compute_type="int8", cpu_threads=8)
P = "Стрім, розмовна українська і російська, суржик, мат: блять, нахуй, хуй, пиздець, сука, їбать."
seg, info = m.transcribe(au, word_timestamps=True, beam_size=5, initial_prompt=P, vad_filter=False,
                         condition_on_previous_text=False)
words = [(w.word.strip(), round(w.start, 2), round(w.end, 2)) for s in seg for w in s.words]
print("язык:", info.language, round(info.language_probability, 2))
# громкость по 0.5 с
rms = [float(np.sqrt((au[i:i + 8000] ** 2).mean())) for i in range(0, len(au), 8000)]
json.dump({"clip": c, "vod_id": v["id"], "offset": a, "words": words, "rms": rms},
          open(WORK / f"src_{c['id']}.json", "w", encoding="utf-8"), ensure_ascii=False)
line = ""
for w, s, e in words:
    line += f"{w}@{s:.1f} "
print(line)
