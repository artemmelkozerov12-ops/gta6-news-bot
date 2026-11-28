#!/usr/bin/env python3
"""Нарезка + уникализация под TikTok. Использование: uniq_clip.py src start end out peak_sec"""
import subprocess, sys
src, start, end, out, peak = sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), sys.argv[4], float(sys.argv[5])
d = end - start
fade = 0.4
# базовый кадр: 720x1280 -> чуть увеличиваем для zoompan, затем 1080x1920 с пульс-зумом на пике громкости
f = (f"[0:v]fps=30,scale=1620:2880:flags=lanczos,"
     f"zoompan=z='1.03+0.09*max(0,1-abs(on/30-{peak})/0.6)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s=1080x1920:fps=30,"
     f"eq=contrast=1.07:saturation=1.14:brightness=0.01,unsharp=5:5:0.6,vignette=PI/6,"
     f"fade=t=in:st=0:d={fade},fade=t=out:st={d-fade}:d={fade},format=yuv420p[v];"
     f"[0:a]loudnorm=I=-16:TP=-1.5:LRA=11,afade=t=in:st=0:d={fade},afade=t=out:st={d-fade}:d={fade},aformat=sample_rates=44100:channel_layouts=stereo[a]")
cmd = ["ffmpeg", "-y", "-loglevel", "error", "-ss", str(start), "-t", str(d), "-i", src,
       "-filter_complex", f, "-map", "[v]", "-map", "[a]",
       "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out]
subprocess.run(cmd, check=True)
