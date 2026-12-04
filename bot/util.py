"""Общие мелочи: конфиг, .env, логи без секретов, HTTP с повторами."""
from __future__ import annotations

import os
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import yaml

ROOT = Path(__file__).resolve().parent.parent
SECRET_NAMES = (  # GROQ_API_KEY — распознавание речи в облаке Groq
"TELEGRAM_BOT_TOKEN", "TELEGRAM_ADMIN_ID", "GEMINI_API_KEY", "GEMINI_API_KEY_2", "GEMINI_API_KEY_3", "GROQ_API_KEY",
                "TWITCH_CLIENT_ID", "TWITCH_CLIENT_SECRET", "YOUTUBE_API_KEY",
                "MISTRAL_API_KEY", "OPENROUTER_API_KEY", "GH_TOKEN")


def load_dotenv(path: Path = ROOT / ".env") -> None:
    """Подхватить .env для локального запуска. Уже заданные переменные не трогаем.
    Секреты в любом случае чистим от пробелов и переносов строк по краям (в секрете GitHub токен Telegram
    оказался с переносом в конце — из-за него падала каждая отправка)."""
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():  # -sig: Блокнот ставит BOM в начало файла
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
    for name in SECRET_NAMES + ("TELEGRAM_ADMIN_ID",):
        if os.getenv(name) is not None:
            os.environ[name] = os.environ[name].strip()


def load_config(path: Path = ROOT / "config.yaml") -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def env_flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in ("1", "true", "yes", "on")


def redact(text: str) -> str:
    """Вырезать значения секретов из любой строки перед выводом."""
    text = str(text)
    for name in SECRET_NAMES:
        value = os.getenv(name)
        if value and len(value) >= 6:
            text = text.replace(value, "***")
    return text


def push_state(message: str = "state: обновление [skip ci]") -> bool:
    """Только в GitHub Actions: закоммитить и отправить state.json (долгий запуск ничего не потеряет).
    Если файл в репозитории успел поменяться — побеждает наш, более свежий."""
    import subprocess

    if os.getenv("GITHUB_ACTIONS") != "true":
        return False
    git = ["git", "-c", "user.name=kalatay-clips-bot", "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com"]
    try:
        if subprocess.run(git + ["diff", "--quiet", "--", "state.json"]).returncode == 0:
            return True
        subprocess.run(git + ["add", "state.json"], check=True, capture_output=True)
        subprocess.run(git + ["commit", "-m", message], check=True, capture_output=True)
        for _ in range(3):
            if subprocess.run(git + ["pull", "--rebase", "--autostash", "-X", "theirs"], capture_output=True).returncode == 0 \
                    and subprocess.run(git + ["push"], capture_output=True).returncode == 0:
                return True
            subprocess.run(git + ["rebase", "--abort"], capture_output=True)
            time.sleep(5)
    except Exception as e:
        print(f"[state] не смог сохранить в репозиторий: {type(e).__name__}", flush=True)
    return False


def log(*parts) -> None:
    stamp = datetime.now().strftime("%H:%M:%S")
    msg = redact(" ".join(str(p) for p in parts))
    try:
        print(f"[{stamp}] {msg}", flush=True)
    except UnicodeEncodeError:  # старые консоли Windows
        print(f"[{stamp}] {msg}".encode(sys.stdout.encoding or "utf-8", "replace").decode(), flush=True)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


RETRY_STATUS = {429, 500, 502, 503, 504}


class Http:
    """httpx.Client + повторы с экспоненциальной паузой на 429/5xx и сетевых ошибках."""

    def __init__(self, cfg: dict):
        h = cfg.get("http", {})
        self.retries = int(h.get("retries", 3))
        self.backoff = float(h.get("backoff_seconds", 2))
        self.client = httpx.Client(
            timeout=float(h.get("timeout_seconds", 20)),
            follow_redirects=True,
            headers={
                "User-Agent": h.get("user_agent", "Mozilla/5.0"),
                "Accept-Language": "en-US,en;q=0.9,ru;q=0.8",
            },
        )

    def request(self, method: str, url: str, **kw) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                r = self.client.request(method, url, **kw)
                if r.status_code not in RETRY_STATUS:
                    return r
                wait = self._retry_after(r) or self.backoff * 2**attempt
                last_exc = httpx.HTTPStatusError(f"HTTP {r.status_code}", request=r.request, response=r)
            except (httpx.TransportError, httpx.TimeoutException) as e:
                wait = self.backoff * 2**attempt
                last_exc = e
            if attempt < self.retries:
                time.sleep(min(wait, 60) + random.uniform(0, 0.5))
        assert last_exc is not None
        raise last_exc

    def get(self, url: str, **kw) -> httpx.Response:
        return self.request("GET", url, **kw)

    def post(self, url: str, **kw) -> httpx.Response:
        return self.request("POST", url, **kw)

    @staticmethod
    def _retry_after(r: httpx.Response) -> float | None:
        value = r.headers.get("retry-after")
        if value and value.isdigit():
            return float(value)
        # Telegram кладёт паузу в тело: {"parameters": {"retry_after": 5}}
        try:
            return float(r.json()["parameters"]["retry_after"])
        except Exception:
            return None
