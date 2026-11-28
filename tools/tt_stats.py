"""Статистика нарезок TikTok по списку ссылок (yt-dlp, без входа): просмотры, лайки, длина, описание.
python tools/tt_stats.py links.txt → work/tt_stats.json + топ в консоль; --download N скачивает топ-N в work/tt/"""
import json, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from yt_dlp import YoutubeDL

ROOT = Path(__file__).resolve().parents[1]
links = [l.strip() for l in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines() if "/video/" in l]
links = list(dict.fromkeys(links))


def info(u):
    try:
        with YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True}) as y:
            i = y.extract_info(u, download=False)
        return {"url": u, "author": i.get("uploader"), "views": i.get("view_count") or 0,
                "likes": i.get("like_count") or 0, "comments": i.get("comment_count") or 0,
                "shares": i.get("repost_count") or 0, "dur": i.get("duration"), "date": i.get("upload_date"),
                "desc": i.get("description") or i.get("title"), "w": i.get("width"), "h": i.get("height")}
    except Exception as e:
        return {"url": u, "error": str(e)[:100]}


with ThreadPoolExecutor(6) as ex:
    rows = list(ex.map(info, links))
ok = sorted([r for r in rows if "views" in r], key=lambda r: -r["views"])
(ROOT / "work").mkdir(exist_ok=True)
json.dump(ok, open(ROOT / "work" / "tt_stats.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(f"ок {len(ok)} из {len(links)}")
for r in ok[:40]:
    print(f'{r["views"]:>9} ❤{r["likes"]:>7} 💬{r["comments"]:>5} {r["dur"]:>4}с {r["date"]} | {(r["desc"] or "")[:85]}')
if "--download" in sys.argv:
    n = int(sys.argv[sys.argv.index("--download") + 1])
    d = ROOT / "work" / "tt"
    d.mkdir(exist_ok=True)
    with YoutubeDL({"quiet": True, "no_warnings": True, "outtmpl": str(d / "%(view_count)s_%(id)s.%(ext)s")}) as y:
        y.download([r["url"] for r in ok[:n]])
