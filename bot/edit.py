"""Монтаж нарезки 1080x1920.
1) plan()   — отрезки от Gemini → резы по паузам между словами, длина видео 15–25 с.
2) render() — хук → вспышка + whoosh → история; кроп по лицам (плавно следит за людьми), один пуш-зум,
              цвет/резкость/виньетка/зерно, скорость 1.02, мем-подпись сверху только на время хука, громкость −14 LUFS.
3) banner() — стоп-кадр ровно посередине + баннер (зелёный фон вырезается, играет звук баннера), потом видео дальше;
              для YouTube — с пиком мата."""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from .media import FF, duration
from .util import ROOT, log

W, H = 1080, 1920
SRC_W, SRC_H = 1920, 1080


# ---------- 1. план ----------
def _snap(t: float, words: list, start: bool) -> float:
    """Граница не должна резать слово: внутри слова → к его началу (для начала) или концу (для конца)."""
    for w, a, b in words:
        if a - 0.05 < t < b + 0.05:
            return max(0.0, a - 0.08) if start else b + 0.12
    return t


def plan(d: dict, words: list, cfg: dict, win_dur: float) -> dict | None:
    e = cfg["edit"]
    sp = float(e["speed"])
    # слабая модель иногда ставит время за пределами куска — такие отрезки выкидываем, остальные обрезаем по куску
    story = sorted([(max(0.0, float(s["start"])), min(win_dur, float(s["end"]))) for s in d.get("story", [])
                    if float(s["start"]) < win_dur - 1 and float(s["end"]) > 1])
    story = [(a, b) for a, b in story if b - a > 0.8]
    if not story:
        return None
    story = [(max(0.0, _snap(a, words, True)), min(win_dur, _snap(b, words, False))) for a, b in story]
    merged: list[list[float]] = []
    for a, b in story:  # слить перекрытия и стыки < 0.4 с
        if merged and a <= merged[-1][1] + 0.4:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    # завязка и развязка обязаны попасть в ролик: от setup_at до punch_at + реакция
    su, pu = d.get("setup_at"), d.get("punch_at")
    if isinstance(su, (int, float)) and 0 <= su < win_dur and su < merged[0][0]:
        merged[0][0] = _snap(float(su), words, True)
    if isinstance(pu, (int, float)) and 0 < pu < win_dur and pu + 0.8 > merged[-1][1]:
        merged[-1][1] = min(win_dur, _snap(float(pu) + 1.0, words, False))
    hs, he = float(d["hook"]["start"]), float(d["hook"]["end"])
    lo, hi = merged[0][0], merged[-1][1]
    if he - hs < 1.0 or he - hs > 4.0 or he < lo or hs > hi:  # хук 1–4 с внутри истории; иначе 2.2 с вокруг панчлайна
        z = float(d.get("zoom_at") or hi - 1.5)
        z = min(max(z, lo + 1.2), hi - 1.0)
        hs, he = z - 1.2, z + 1.0
    hs, he = max(0.0, _snap(hs, words, True)), min(win_dur, _snap(he, words, False))

    def total() -> float:
        return ((he - hs) + sum(b - a for a, b in merged)) / sp

    # короче 15 с — добираем ЗАВЯЗКУ (до момента): после панчлайна — максимум 2 с реакции, иначе смысл теряется
    end0, guard = merged[-1][1], 0
    while total() < e["min_video"] and guard < 80:
        guard += 1
        if merged[-1][1] < min(win_dur, end0 + 2.0) - 0.05:
            merged[-1][1] = min(win_dur, end0 + 2.0, merged[-1][1] + 0.5)
        elif merged[0][0] > 0.3:
            merged[0][0] = max(0.0, merged[0][0] - 0.5)
        else:
            break
    merged[0][0] = _snap(merged[0][0], words, True)
    merged[-1][1] = min(win_dur, _snap(merged[-1][1], words, False))
    if total() < e["min_video"] - 0.3:
        return None
    # длиннее 25 с — режем с начала истории (концовку не трогаем)
    while total() > e["max_video"] and merged:
        over = (total() - e["max_video"]) * sp + 0.05
        a, b = merged[0]
        if b - a - over > 2.0:
            merged[0][0] = _snap(a + over, words, True)
            break
        merged.pop(0)
    if not merged:
        return None
    zoom = float(d.get("zoom_at") or 0)
    return {"hook": (hs, he), "story": [tuple(x) for x in merged], "zoom_src": zoom, "total": total()}


# ---------- 2. кроп по лицам ----------
_det = []


def _detectors():
    if not _det:
        import cv2

        tmp = Path(tempfile.gettempdir())  # OpenCV не открывает пути с кириллицей — модели во временную папку
        for name in ("haarcascade_frontalface_default.xml", "haarcascade_profileface.xml"):
            dst = tmp / f"kcb_{name}"
            if not dst.exists():
                shutil.copy(Path(cv2.__file__).parent / "data" / name, dst)
            _det.append(cv2.CascadeClassifier(str(dst)))
    return _det


def track_x(src: Path, a: float, b: float, cw: int) -> list[tuple[float, float]]:
    """Ключевые точки (время от начала отрезка, x кропа): кроп ширины cw покрывает как можно больше лиц,
    двигается плавно (не дёргается)."""
    import cv2

    fps = 4
    raw = subprocess.run([FF, "-v", "error", "-ss", f"{a:.2f}", "-t", f"{b - a:.2f}", "-i", str(src), "-vf",
                          f"fps={fps},scale=960:540,format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
    frames = np.frombuffer(raw, dtype=np.uint8)
    frames = frames[: len(frames) // (960 * 540) * 960 * 540].reshape(-1, 540, 960)
    sx = SRC_W / 960
    xs = []
    last = (SRC_W - cw) / 2
    front, profile = _detectors()
    for g in frames:
        faces = []  # (центр X в кадре 1920, ширина лица)
        for (x, y, w, h) in front.detectMultiScale(g, 1.1, 5, minSize=(40, 40)):
            faces.append(((x + w / 2) * sx, w * sx))
        for (x, y, w, h) in profile.detectMultiScale(g, 1.1, 5, minSize=(40, 40)):  # профиль влево
            faces.append(((x + w / 2) * sx, w * sx))
        for (x, y, w, h) in profile.detectMultiScale(cv2.flip(g, 1), 1.1, 5, minSize=(40, 40)):  # профиль вправо
            faces.append(((960 - x - w / 2) * sx, w * sx))
        if faces:
            best, best_x = -1.0, last
            for x0 in np.arange(0, SRC_W - cw + 1, 20):
                inside = sum(fw for cx, fw in faces if x0 + fw * 0.3 <= cx <= x0 + cw - fw * 0.3)
                # при равенстве — ближе к прошлому положению (меньше движения)
                val = inside - abs(x0 - last) * 0.02
                if val > best:
                    best, best_x = val, float(x0)
            last = best_x
        xs.append(last)
    if not xs:
        return [(0.0, (SRC_W - cw) / 2)]
    xs = np.array(xs)
    k = 5  # медиана убирает случайные срабатывания
    pad = np.pad(xs, (k // 2, k // 2), mode="edge")
    xs = np.array([np.median(pad[i:i + k]) for i in range(len(xs))])
    out, cur = [], xs[0]
    for i, x in enumerate(xs):  # не быстрее 260 px/с
        step = 260 / fps
        cur = cur + max(-step, min(step, x - cur))
        out.append((i / fps, float(cur)))
    return out[::2] if len(out) > 2 else out


def _x_expr(keys: list[tuple[float, float]], sp: float) -> str:
    """Кусочно-линейное x(t) для фильтра crop (t — время уже ускоренного отрезка)."""
    keys = [(t / sp, x) for t, x in keys]
    if len(keys) == 1:
        return f"{keys[0][1]:.0f}"
    expr = f"{keys[-1][1]:.0f}"
    for (t0, x0), (t1, x1) in reversed(list(zip(keys, keys[1:]))):
        expr = f"if(lt(t,{t1:.2f}),{x0:.1f}+({x1 - x0:.1f})*(t-{t0:.2f})/{max(t1 - t0, 0.01):.2f},{expr})"
    return expr


# ---------- общее ----------
def _run(args: list[str], what: str) -> None:
    r = subprocess.run([FF, "-nostdin", "-v", "error", "-y"] + args, capture_output=True, text=True, errors="replace")
    if r.returncode:
        raise RuntimeError(f"ffmpeg ({what}): {r.stderr[-1500:]}")


def _esc(p: Path) -> str:
    return str(p).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def _ass(path: Path, text: str, until: float, cfg: dict) -> None:
    e = cfg["edit"]
    ts = lambda x: f"0:00:{x:05.2f}"
    text = text.replace("\n", "\\N")
    path.write_text("\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 0", "[V4+ Styles]",
        "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,"
        "StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding",
        f"Style: Hook,{e['hook_font']},{e['hook_size']},&H0000F0FF,&H0000F0FF,&H00000000,&H90000000,0,0,0,0,"
        "100,100,0,0,1,9,4,8,60,60,70,1",
        "[Events]", "Format: Layer,Start,End,Style,Effect,Text",
        f"Dialogue: 0,{ts(0)},{ts(until)},Hook,,{{\\fad(100,0)\\t(0,220,\\fscx110\\fscy110)\\t(220,450,\\fscx100\\fscy100)}}"
        f"{text}"]), encoding="utf-8")


def _segments(p: dict) -> list[tuple[float, float]]:
    return [p["hook"]] + list(p["story"])


def timeline_map(p: dict, sp: float):
    """Время в исходном куске → время в готовом видео (для пика и зума). None — момент не попал в видео."""
    offs, t = [], 0.0
    for a, b in _segments(p):
        offs.append((a, b, t))
        t += (b - a) / sp

    def f(x: float, prefer_story: bool = True):
        hits = [(off + (x - a) / sp) for a, b, off in offs if a - 0.02 <= x <= b + 0.02]
        if not hits:
            return None
        return hits[-1] if prefer_story else hits[0]
    return f


# ---------- 2. основной монтаж ----------
def render(src: Path, p: dict, caption: str, out: Path, cfg: dict) -> Path:
    e = cfg["edit"]
    sp, cw = float(e["speed"]), int(e["crop_w"])
    fh = round(SRC_H * W / cw / 2) * 2            # высота картинки после кропа (810 → 1440)
    top = max(0, (H - fh) // 2 + 40)               # чуть ниже центра: сверху место под мем-подпись
    segs = _segments(p)
    ins, fc = [], []
    for s, t in segs:
        ins += ["-ss", f"{s:.3f}", "-t", f"{t - s:.3f}", "-i", str(src)]
    for i, (s, t) in enumerate(segs):
        d = (t - s) / sp
        x = _x_expr(track_x(src, s, t, cw), sp)
        fc.append(f"[{i}:v]setpts=(PTS-STARTPTS)/{sp},fps=30,crop={cw}:{SRC_H}:x='{x}':y=0,split=2[a{i}][b{i}]")
        fc.append(f"[a{i}]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=28:6,"
                  f"eq=brightness=-0.18[bg{i}]")
        fc.append(f"[b{i}]scale={W}:{fh}:flags=lanczos[fg{i}]")
        fc.append(f"[bg{i}][fg{i}]overlay=0:{top},setsar=1[v{i}]")
        fc.append(f"[{i}:a]atempo={sp},asetpts=PTS-STARTPTS,aformat=sample_rates=44100:channel_layouts=stereo,"
                  f"afade=t=in:d=0.03,afade=t=out:st={max(d - 0.04, 0):.3f}:d=0.04[au{i}]")
    n = len(segs)
    fc.append("".join(f"[v{i}][au{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[vc][ac]")
    hd = (segs[0][1] - segs[0][0]) / sp
    total = sum(t - s for s, t in segs) / sp
    fc.append(f"[vc]eq=brightness='min(1,max(0,1-abs(t-{hd:.3f})/0.12)*1.1)':eval=frame,"
              f"eq=contrast=1.07:saturation=1.15:gamma=0.97,unsharp=5:5:0.55,vignette=PI/6,noise=alls=3:allf=t[vg]")
    z0 = timeline_map(p, sp)(p["zoom_src"]) if p.get("zoom_src") else None
    if z0 is None or z0 < hd + 0.3:
        z0 = min(total - 2.0, hd + (total - hd) * 0.7)
    pul = f"min(clip((t-{z0:.2f})/0.22,0,1),clip(({z0 + 1.6:.2f}-t)/0.35,0,1))"
    Z = f"(1+{float(e['zoom'])}*{pul})"
    fy = top + fh / 2  # зумим в центр картинки с людьми
    ass = out.with_suffix(".ass")
    _ass(ass, caption, hd, cfg)
    fc.append(f"[vg]scale=w='trunc({W}*{Z}/2)*2':h='trunc({H}*{Z}/2)*2':eval=frame,"
              f"crop={W}:{H}:x='(iw-{W})/2':y='min(max(0,{fy:.0f}*{Z}-{fy:.0f}),ih-{H})',"
              f"ass='{_esc(ass)}':fontsdir='{_esc(ROOT / 'assets' / 'fonts')}',format=yuv420p[vf]")
    ms = int(max(hd - 0.3, 0) * 1000)
    fc.append(f"anoisesrc=d=0.6:c=pink:a=0.45,highpass=f=400,afade=t=in:d=0.3,afade=t=out:st=0.3:d=0.3,"
              f"adelay={ms}|{ms},aformat=sample_rates=44100:channel_layouts=stereo[wh]")
    fc.append(f"[ac][wh]amix=inputs=2:duration=first:normalize=0,loudnorm=I={e['loudness']}:TP=-1.5[ao]")
    _run(ins + ["-filter_complex", ";".join(fc), "-map", "[vf]", "-map", "[ao]", "-c:v", "libx264", "-preset",
                "medium", "-crf", str(e["crf"]), "-r", "30", "-c:a", "aac", "-b:a", "160k", "-ar", "44100",
                "-movflags", "+faststart", "-map_metadata", "-1", str(out)], "монтаж")
    ass.unlink(missing_ok=True)
    return out


def bleeps(p: dict, words: list, cfg: dict) -> list[tuple[float, float, str]]:
    """Где пикать мат в готовом видео (до баннера): [(начало, конец, слово)]."""
    rx = re.compile(cfg["profanity"])
    sp, pad = float(cfg["edit"]["speed"]), float(cfg["edit"]["bleep_pad"])
    out = []
    offs, t = [], 0.0
    for a, b in _segments(p):
        offs.append((a, b, t))
        t += (b - a) / sp
    for w, ws, we in words:
        clean = re.sub(r"[^\w*]", "", w.lower())
        if not clean or not (rx.match(clean) or "*" in clean):
            continue
        for a, b, off in offs:  # слово может попасть и в хук, и в историю — пикаем везде
            if a - 0.05 <= ws and we <= b + 0.05:
                s = off + (ws - a) / sp - pad
                out.append((max(0.0, s), s + max((we - ws) / sp, 0.3) + 2 * pad, w))
    return out


# ---------- 3. баннер посередине ----------
def banner(main: Path, banner_file: Path, out: Path, cfg: dict, beeps: list | None = None) -> Path:
    b = cfg["banners"]
    d = duration(main)
    bd = duration(banner_file)
    # баннер начинается ровно на половине ИТОГОВОЙ длины ролика (видео + баннер): ролик 20 с → баннер с 10-й секунды
    mid = round(min((d + bd) / 2, d - 1.0), 3)
    bw = int(W * float(b["scale"])) // 2 * 2
    ain = "[0:a]aformat=sample_rates=44100:channel_layouts=stereo"
    if beeps:
        en = "+".join(f"between(t,{x:.3f},{y:.3f})" for x, y, _ in beeps)
        ain += f",volume='if({en},0,1)':eval=frame[am0];" \
               f"sine=f=1000:d={d + 1:.2f},volume=0.25,aformat=sample_rates=44100:channel_layouts=stereo," \
               f"volume='if({en},1,0)':eval=frame[sn];[am0][sn]amix=inputs=2:duration=first:normalize=0"
    fc = (f"[0:v]split=2[v1][v2];"
          f"[v1]trim=0:{mid},setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration={bd:.3f}[va];"
          f"[v2]trim=start={mid},setpts=PTS-STARTPTS[vb];"
          f"[1:v]scale={bw}:-2,chromakey={b['chroma']},format=rgba,setpts=PTS-STARTPTS+{mid}/TB[bn];"
          f"[va][bn]overlay=(W-w)/2:(H-h)/2:enable='between(t,{mid},{mid + bd:.3f})':eof_action=pass[vab];"
          f"[vab][vb]concat=n=2:v=1:a=0,format=yuv420p[vout];"
          f"{ain},asplit=2[x1][x2];"
          f"[x1]atrim=0:{mid},asetpts=PTS-STARTPTS[aa];"
          f"[1:a]aformat=sample_rates=44100:channel_layouts=stereo,asetpts=PTS-STARTPTS[ba];"
          f"[x2]atrim=start={mid},asetpts=PTS-STARTPTS[ab];"
          f"[aa][ba][ab]concat=n=3:v=0:a=1[aout]")
    _run(["-i", str(main), "-i", str(banner_file), "-filter_complex", fc, "-map", "[vout]", "-map", "[aout]",
          "-c:v", "libx264", "-preset", "medium", "-crf", str(cfg["edit"]["crf"]), "-r", "30", "-c:a", "aac",
          "-b:a", "160k", "-movflags", "+faststart", "-map_metadata", "-1", str(out)], "баннер")
    log(f"   {out.name}: видео {d:.1f} с + баннер {bd:.1f} с с {mid:.1f} по {mid + bd:.1f} с → итог {duration(out):.1f} с")
    return out


def proxy(src: Path, out: Path) -> Path:
    """Лёгкая копия куска для Gemini (360p, ~3 МБ на минуту)."""
    _run(["-i", str(src), "-vf", "scale=-2:360,fps=15", "-c:v", "libx264", "-preset", "veryfast", "-crf", "32",
          "-c:a", "aac", "-b:a", "48k", "-ac", "1", str(out)], "превью для Gemini")
    return out
