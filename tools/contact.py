"""Раскадровка: кадры из нескольких роликов рядом (для сравнения вариантов). contact.py out.jpg t1,t2,... a.mp4 b.mp4"""
import io, subprocess, sys
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw

FF = imageio_ffmpeg.get_ffmpeg_exe()
out, times, vids = Path(sys.argv[1]), [float(x) for x in sys.argv[2].split(",")], sys.argv[3:]
W, H = 270, 480
sheet = Image.new("RGB", (W * len(times), H * len(vids) + 30 * len(vids)), "white")
d = ImageDraw.Draw(sheet)
for r, v in enumerate(vids):
    d.text((6, r * (H + 30) + 8), Path(v).name, fill="black")
    for c, t in enumerate(times):
        png = subprocess.run([FF, "-v", "error", "-ss", str(t), "-i", v, "-frames:v", "1", "-f", "image2pipe",
                              "-vcodec", "png", "-"], capture_output=True).stdout
        if png:
            sheet.paste(Image.open(io.BytesIO(png)).resize((W, H)), (c * W, r * (H + 30) + 30))
sheet.save(out, quality=88)
print(out)
