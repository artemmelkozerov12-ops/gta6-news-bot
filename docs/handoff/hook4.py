#!/usr/bin/env python3
"""clip4: хук (самый громкий момент) -> вспышка -> видео без «мёртвых» кусков, пуш-зумы, цвет, затухания, whoosh."""
import numpy as np, subprocess
SRC = "/mnt/user-data/uploads/ввв.mp4"
OUT = "/home/claude/clipper/top4/clip4_hook.mp4"
a = np.frombuffer(open('/tmp/avv.raw', 'rb').read(), dtype=np.int16).astype(np.float64)
sr = 8000
def rms_at(t):  # громкость в окне 0.1 с
    s = int(t * sr); return float(np.sqrt((a[s:s + sr // 10] ** 2).mean()))
def snap(t, w=0.35):  # сдвиг границы реза на ближайшую тихую точку
    c = np.arange(t - w, t + w, 0.05)
    return float(c[int(np.argmin([rms_at(x) for x in c]))])
# (начало, конец, пики-абсолютные) - абсолютные секунды стрима
segs = [
    (1125.8, 1128.9, [1126.5], 1.0, 1.14),    # хук: самый громкий момент, жёсткий зум
    (1122.0, 1132.4, [1126.5, 1130.0], 1.03, 1.08),
    (1135.0, 1138.2, [], 1.08, 1.03),
    (1142.2, 1146.0, [1142.5], 1.03, 1.09),
]
fixed = []
for i, (s, e, pk, z0, z1) in enumerate(segs):
    s2 = s if i == 0 else snap(s)      # хук режем точно, остальное по паузам
    e2 = e if i == 0 else snap(e)
    fixed.append((s2, e2, pk, z0, z1))
fv, fa, T = [], [], []
for i, (s, e, pk, z0, z1) in enumerate(fixed):
    L = e - s; T.append(L)
    bump = "+".join(f"0.07*max(0,1-abs(on/30-{p - s:.2f})/0.5)" for p in pk) or "0"
    z = f"{z0}+({z1}-{z0})*on/{30 * L:.2f}+{bump}"
    fv.append(f"[0:v]trim=start={s:.2f}:end={e:.2f},setpts=PTS-STARTPTS,fps=30,scale=1620:2880:flags=bilinear,"
              f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s=1080x1920:fps=30,setsar=1[v{i}]")
    fa.append(f"[0:a]atrim=start={s:.2f}:end={e:.2f},asetpts=PTS-STARTPTS,afade=t=in:d=0.03,afade=t=out:st={L - 0.03:.2f}:d=0.03,"
              f"aformat=sample_rates=44100:channel_layouts=stereo[a{i}]")
n = len(fixed); th = T[0]; total = sum(T)
cat = "".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[vc][ac]"
vf = (f"[vc]eq=brightness='min(1,max(0,1-abs(t-{th:.2f})/0.13)*1.3)':eval=frame,"
      f"eq=contrast=1.08:saturation=1.16:brightness=0.01,unsharp=5:5:0.6,vignette=PI/6,"
      f"fade=t=in:st=0:d=0.2,fade=t=out:st={total - 0.4:.2f}:d=0.4,format=yuv420p[v]")
whoosh_ms = int((th - 0.3) * 1000)
af = (f"anoisesrc=d=0.5:c=pink:a=0.35,highpass=f=600,afade=t=in:d=0.3,afade=t=out:st=0.3:d=0.2,"
      f"aformat=sample_rates=44100:channel_layouts=stereo,adelay={whoosh_ms}|{whoosh_ms}[wh];"
      f"[ac]aformat=sample_rates=44100:channel_layouts=stereo[am];[am][wh]amix=inputs=2:duration=first:normalize=0,"
      f"loudnorm=I=-16:TP=-1.5:LRA=11,afade=t=out:st={total - 0.4:.2f}:d=0.4[a]")
fc = ";".join(fv + fa + [cat, vf, af])
cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", SRC, "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
       "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", OUT]
print("сегменты:", [(round(s, 2), round(e, 2)) for s, e, *_ in fixed], f"итог ~{total:.1f}s")
subprocess.run(cmd, check=True)
