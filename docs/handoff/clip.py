#!/usr/bin/env python3
"""Нарезки: python3 clip.py [in] [out]
mode=webka  -> 1080x1920 H.264, без баннера
mode=banner -> СТОП-КАДР ровно посередине + баннер (видео на зелёном фоне, фон вырезается, звук баннера играет),
               потом видео продолжается. На каждый баннер из config.banners - отдельный файл (TikTok / Reels).
"""
import json, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
cfg = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
src = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "in"
dst = Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / "out"
dst.mkdir(parents=True, exist_ok=True)
W, H, FPS = cfg["width"], cfg["height"], cfg["fps"]
STEREO = "aformat=sample_rates=44100:channel_layouts=stereo"

def dur(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                       capture_output=True, text=True)
    return float(r.stdout.strip())

def has_audio(p):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                        "-of", "csv=p=0", str(p)], capture_output=True, text=True)
    return bool(r.stdout.strip())

NORM = (f"split=2[bg][fg];[bg]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=30:5[bgb];"
        f"[fg]scale={W}:{H}:force_original_aspect_ratio=decrease[fgs];[bgb][fgs]overlay=(W-w)/2:(H-h)/2,"
        f"fps={FPS},format=yuv420p,setsar=1")
ENC = ["-c:v", "libx264", "-preset", cfg["preset"], "-crf", str(cfg["crf"]), "-c:a", "aac", "-ar", "44100",
       "-ac", "2", "-b:a", "160k", "-movflags", "+faststart"]

def run(cmd):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error"] + cmd, check=True)

files = sorted(p for p in src.iterdir() if p.suffix.lower() in {".mp4", ".mov", ".mkv", ".webm"})
if not files:
    sys.exit(f"Нет видео в {src}")

for p in files:
    d, a = dur(p), has_audio(p)
    if cfg["mode"] == "webka":
        out = dst / f"{p.stem}_webka.mp4"
        ain = [] if a else ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
        print(f"-> {p.name} ({d:.1f}s) webka" + (f"  ВНИМАНИЕ: длиннее {cfg['max_total']}s" if d > cfg["max_total"] else ""))
        run(["-i", str(p)] + ain + ["-filter_complex", f"[0:v]{NORM}[v]", "-map", "[v]",
             "-map", "0:a" if a else "1:a", "-shortest"] + ENC + [str(out)])
        continue
    for b in cfg["banners"]:
        bp = HERE / b
        if not bp.exists():
            sys.exit(f"Нет баннера: {bp}")
        bd, mid = dur(bp), d / 2
        total = d + bd
        warn = []
        if d < cfg["min_duration"]: warn.append(f"короче {cfg['min_duration']}s")
        if total > cfg["max_total"]: warn.append(f"итог {total:.1f}s > {cfg['max_total']}s")
        print(f"-> {p.name} + {bp.stem}: баннер на {mid:.1f}s, стоп {bd:.1f}s, итог {total:.1f}s"
              + (f"  ВНИМАНИЕ: {', '.join(warn)}" if warn else ""))
        out = dst / f"{p.stem}_{bp.stem}.mp4"
        ain = [] if a else ["-f", "lavfi", "-t", str(d), "-i", "anullsrc=r=44100:cl=stereo"]
        ai = "0:a" if a else "2:a"
        ba = (f"[1:a]{STEREO},asetpts=PTS-STARTPTS[ba];" if has_audio(bp)
              else f"anullsrc=r=44100:cl=stereo,atrim=0:{bd}[ba];")
        f = (f"[0:v]{NORM}[v];[v]split=2[v1][v2];"
             f"[v1]trim=0:{mid},setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration={bd}[va];"
             f"[v2]trim=start={mid},setpts=PTS-STARTPTS[vb];"
             f"[1:v]scale={int(W*cfg['banner_scale_pct']/100)}:-2,"
             f"chromakey={cfg['chroma_color']}:{cfg['chroma_similarity']}:{cfg['chroma_blend']},"
             f"format=rgba,setpts=PTS-STARTPTS+{mid}/TB[bn];"
             f"[va][bn]overlay=(W-w)/2:(H-h)/2:enable='between(t,{mid},{mid+bd})':eof_action=pass[vab];"
             f"[vab][vb]concat=n=2:v=1:a=0[vout];"
             f"[{ai}]{STEREO},atrim=0:{mid},asetpts=PTS-STARTPTS[aa];"
             f"{ba}"
             f"[{ai}]{STEREO},atrim=start={mid},asetpts=PTS-STARTPTS[ab];"
             f"[aa][ba][ab]concat=n=3:v=0:a=1[aout]")
        run(["-i", str(p), "-i", str(bp)] + ain + ["-filter_complex", f, "-map", "[vout]", "-map", "[aout]"] + ENC + [str(out)])
print("Готово:", dst)
