#!/usr/bin/env python3
"""var3: убрать плашку Kalatay3 и чёрную полосу, перекомпоновать кадр под 9:16 (игра сверху, камера снизу, размытый фон),
хук (самый громкий момент) -> вспышка -> видео без тихих кусков, пуш-зумы, цвет, whoosh."""
import numpy as np, subprocess
SRC = "/mnt/user-data/uploads/привет.mp4"
OUT = "/home/claude/clipper/top4/var3_hook.mp4"
W0 = 746.0  # начало окна в стриме
a = np.frombuffer(open('/tmp/ap.raw', 'rb').read(), dtype=np.int16).astype(np.float64)
sr = 8000
def rms_at(t):
    s = int(t * sr); return float(np.sqrt((a[s:s + sr // 10] ** 2).mean()))
def snap(t, w=0.3):
    c = np.arange(t - w, t + w, 0.05)
    return float(c[int(np.argmin([rms_at(x) for x in c]))])
# (начало, конец, пики) в секундах от начала окна; z0->z1 медленный зум
segs = [
    (23.2, 26.7, [24.25], 1.00, 1.10, False),   # хук
    (1.0, 8.0, [3.75, 6.75], 1.02, 1.08, True),
    (10.4, 12.5, [11.75], 1.08, 1.02, True),
    (15.4, 27.6, [19.75, 24.25, 27.0], 1.02, 1.09, True),
    (30.3, 32.0, [30.75], 1.06, 1.02, True),
]
fixed = []
for s, e, pk, z0, z1, sn in segs:
    if sn: s, e = snap(W0 + s) - W0, snap(W0 + e) - W0
    fixed.append((s, e, pk, z0, z1))
n = len(fixed)
# 5 копий видео и аудио
fc = [f"[0:v]split={n}" + "".join(f"[s{i}]" for i in range(n))]
T = []
for i, (s, e, pk, z0, z1) in enumerate(fixed):
    L = e - s; T.append(L); S, E = W0 + s, W0 + e
    bump = "+".join(f"0.07*max(0,1-abs(t-{p - s:.2f})/0.4)" for p in pk) or "0"
    Z = f"({z0}+({z1}-{z0})*t/{L:.2f}+{bump})"
    fc.append(
        f"[s{i}]trim=start={S:.2f}:end={E:.2f},setpts=PTS-STARTPTS,fps=30,split=3[a{i}][b{i}][c{i}];"
        f"[a{i}]crop=640:405:0:640,scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=40:8,eq=brightness=-0.18[bg{i}];"
        f"[b{i}]crop=640:538:40:100,scale=1080:908[g{i}];"
        f"[c{i}]crop=640:405:0:640,scale=1080:683[cm{i}];"
        f"[bg{i}][g{i}]overlay=0:170[t{i}];[t{i}][cm{i}]overlay=0:1078,"
        f"scale=w='trunc(1080*{Z}/2)*2':h='trunc(1920*{Z}/2)*2':eval=frame:flags=bicubic,crop=1080:1920,setsar=1[v{i}]")
    fc.append(f"[0:a]atrim=start={S:.2f}:end={E:.2f},asetpts=PTS-STARTPTS,afade=t=in:d=0.03,afade=t=out:st={L - 0.03:.2f}:d=0.03,"
              f"aformat=sample_rates=44100:channel_layouts=stereo[a_{i}]")
total, th = sum(T), T[0]
fc.append("".join(f"[v{i}][a_{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[vc][ac]")
fc.append(f"[vc]eq=brightness='min(1,max(0,1-abs(t-{th:.2f})/0.13)*1.3)':eval=frame,"
          f"eq=contrast=1.08:saturation=1.16:brightness=0.01,unsharp=5:5:0.6,vignette=PI/6,"
          f"fade=t=in:st=0:d=0.2,fade=t=out:st={total - 0.4:.2f}:d=0.4,format=yuv420p[v]")
wh = int((th - 0.3) * 1000)
fc.append(f"anoisesrc=d=0.5:c=pink:a=0.35,highpass=f=600,afade=t=in:d=0.3,afade=t=out:st=0.3:d=0.2,"
          f"aformat=sample_rates=44100:channel_layouts=stereo,adelay={wh}|{wh}[wh];"
          f"[ac]aformat=sample_rates=44100:channel_layouts=stereo[am];[am][wh]amix=inputs=2:duration=first:normalize=0,"
          f"loudnorm=I=-16:TP=-1.5:LRA=11,afade=t=out:st={total - 0.4:.2f}:d=0.4[a]")
cmd = ["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-i", SRC, "-filter_complex", ";".join(fc),
       "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
       "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", OUT]
print("сегменты:", [(round(s, 2), round(e, 2)) for s, e, *_ in fixed], f"итог ~{total:.1f}s")
subprocess.run(cmd, check=True)
