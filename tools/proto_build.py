"""Прототип, шаг 2: монтаж 9:16 в двух вариантах вертикали + версия с запикиванием для YouTube.
A «за людьми» — кроп 9:16 по лицам (OpenCV), B «весь кадр» — 16:9 по центру на размытом фоне.
Хук (самый сильный момент) в начале → вспышка + whoosh → история; цвет, зерно, скорость 1.02, loudnorm -14."""
import json, re, subprocess, sys
from pathlib import Path

import cv2
import imageio_ffmpeg
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
WORK, OUT = ROOT / "work", ROOT / "out"
OUT.mkdir(exist_ok=True)
FF = imageio_ffmpeg.get_ffmpeg_exe()
FONTS = ROOT / "assets" / "fonts"
SP = 1.02  # чуть быстрее оригинала

PROF = re.compile(r"^(бля|блят|бляд|ху[йяеию]|нах[уy]|пизд|піздец|пізд|еб[аеёиоуы]|їб|єб|ебат|ебал|ебан|гандон|залуп|"
                  r"мудак|мудил|сук[аи]|сукин|шлюх|пидор|підор|пидар|курв)")


def faces_x(src: Path, a: float, b: float) -> float:
    """Центр людей по X (0..1) в куске a..b: лица OpenCV на кадрах раз в 0.5 с, медиана."""
    # OpenCV не открывает пути с кириллицей: модель — во временную папку, кадры — через ffmpeg
    import shutil, tempfile
    xml = Path(tempfile.gettempdir()) / "haar_face.xml"
    if not xml.exists():
        shutil.copy(Path(cv2.__file__).parent / "data" / "haarcascade_frontalface_default.xml", xml)
    det = cv2.CascadeClassifier(str(xml))
    raw = subprocess.run([FF, "-v", "error", "-ss", f"{a:.2f}", "-t", f"{b - a:.2f}", "-i", str(src), "-vf",
                          "fps=2,scale=960:540,format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
    frames = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 540, 960)
    xs = []
    for g in frames:
        for (x, y, w, h) in det.detectMultiScale(g, 1.1, 6, minSize=(50, 50)):
            xs.append((x + w / 2) / 960)
    return float(np.median(xs)) if xs else 0.5


def build(job: dict, variant: str, bleep: bool) -> Path:
    src = WORK / job["src"]
    meta = json.load(open(src.with_suffix(".json"), encoding="utf-8"))
    segs = [job["hook"]] + job["main"]
    ins, fc = [], []
    for s, e in segs:
        ins += ["-ss", f"{s:.2f}", "-t", f"{e - s:.3f}", "-i", str(src)]
    for i, (s, e) in enumerate(segs):
        d = (e - s) / SP
        base = f"[{i}:v]setpts=(PTS-STARTPTS)/{SP},fps=30"
        if variant == "A":
            cx = faces_x(src, s, e)
            cw = 608  # 9:16 из 1080 по высоте
            x = int(min(max(cx * 1920 - cw / 2, 0), 1920 - cw))
            fc.append(f"{base},crop={cw}:1080:{x}:0,scale=1080:1920:flags=lanczos,setsar=1[v{i}]")
        else:
            fc.append(f"{base},split=2[a{i}][b{i}]")
            fc.append(f"[a{i}]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=30:6,"
                      f"eq=brightness=-0.15[bg{i}]")
            fc.append(f"[b{i}]crop=1440:1080:240:0,scale=1080:810:flags=lanczos[fg{i}]")  # 4:3 из центра — люди крупнее
            fc.append(f"[bg{i}][fg{i}]overlay=0:(H-h)/2-80,setsar=1[v{i}]")
        fc.append(f"[{i}:a]atempo={SP},asetpts=PTS-STARTPTS,aformat=sample_rates=44100:channel_layouts=stereo,"
                  f"afade=t=in:d=0.03,afade=t=out:st={d - 0.04:.3f}:d=0.04[au{i}]")
    n = len(segs)
    fc.append("".join(f"[v{i}][au{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[vc][ac]")
    hd = (segs[0][1] - segs[0][0]) / SP
    total = sum(e - s for s, e in segs) / SP
    # вспышка на стыке хук → история, цвет, резкость, виньетка, зерно (уникализация)
    fc.append(f"[vc]eq=brightness='min(1,max(0,1-abs(t-{hd:.3f})/0.12)*1.2)':eval=frame,"
              f"eq=contrast=1.07:saturation=1.16:gamma=0.97,unsharp=5:5:0.6,vignette=PI/6,noise=alls=3:allf=t[vg]")
    # один пуш-зум на панчлайне
    z0 = job.get("zoom_at", hd + 1.0)
    pul = f"min(clip((t-{z0})/0.25,0,1),clip(({z0}+1.6-t)/0.35,0,1))"
    Z = f"(1+0.18*{pul})"
    ass = OUT / f"{job['name']}.ass"
    tsf = lambda x: f"0:00:{x:05.2f}"
    ass.write_text("\n".join([
        "[Script Info]", "ScriptType: v4.00+", "PlayResX: 1080", "PlayResY: 1920", "[V4+ Styles]",
        "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,"
        "StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding",
        "Style: Hook,Russo One,84,&H0000F0FF,&H0000F0FF,&H00000000,&H90000000,0,0,0,0,100,100,0,0,1,9,4,8,50,50,230,1",
        "[Events]", "Format: Layer,Start,End,Style,Effect,Text",
        f"Dialogue: 0,{tsf(0)},{tsf(hd)},Hook,,{{\\fad(120,0)\\t(0,250,\\fscx108\\fscy108)\\t(250,500,\\fscx100\\fscy100)}}"
        f"{job['hook_text']}"]), encoding="utf-8")
    ass_f = str(ass).replace("\\", "/").replace(":", "\\:")
    fonts_f = str(FONTS).replace("\\", "/").replace(":", "\\:")
    fc.append(f"[vg]scale=w='trunc(1080*{Z}/2)*2':h='trunc(1920*{Z}/2)*2':eval=frame,"
              f"crop=1080:1920:x='(iw-1080)/2':y='(ih-1920)/2',ass='{ass_f}':fontsdir='{fonts_f}',format=yuv420p[vf]")
    ms = int(max(hd - 0.3, 0) * 1000)
    fc.append(f"anoisesrc=d=0.6:c=pink:a=0.45,highpass=f=400,afade=t=in:d=0.3,afade=t=out:st=0.3:d=0.3,"
              f"adelay={ms}|{ms},aformat=sample_rates=44100:channel_layouts=stereo[wh]")
    ac = "[ac]"
    bleeps = []
    if bleep:
        offs, t = [], 0.0
        for s, e in segs:
            offs.append(t)
            t += (e - s) / SP
        for w, ws, we in meta["words"]:
            if PROF.match(re.sub(r"[^\w*]", "", w.lower())) or "*" in w:
                for i, (s, e) in enumerate(segs):
                    if s - 0.05 <= ws and we <= e + 0.05:
                        a = offs[i] + (ws - s) / SP - 0.05
                        bleeps.append((a, a + max((we - ws) / SP, 0.35) + 0.06, w))
        if bleeps:
            en = "+".join(f"between(t,{x:.3f},{y:.3f})" for x, y, _ in bleeps)
            fc.append(f"[ac]volume='if({en},0,1)':eval=frame[acm]")
            fc.append(f"sine=f=1000:d={total + 1:.2f},volume=0.25,aformat=sample_rates=44100:channel_layouts=stereo,"
                      f"volume='if({en},1,0)':eval=frame[sn]")
            fc.append("[acm][sn]amix=inputs=2:duration=first:normalize=0[acb]")
            ac = "[acb]"
    fc.append(ac + "[wh]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5[ao]")
    out = OUT / f"{job['name']}_{variant}{'_youtube' if bleep else ''}.mp4"
    r = subprocess.run([FF, "-nostdin", "-v", "error", "-y"] + ins + ["-filter_complex", ";".join(fc),
                        "-map", "[vf]", "-map", "[ao]", "-c:v", "libx264", "-preset", "medium", "-crf", "19",
                        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-map_metadata", "-1", str(out)],
                       capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stderr[-2000:])
    print(out.name, f"{total:.1f} с", "запикано:", [(round(a, 1), w) for a, _, w in bleeps])
    return out


if __name__ == "__main__":
    job = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    for var in ("A", "B"):
        build(job, var, bleep=False)
    build(job, "A", bleep=True)
