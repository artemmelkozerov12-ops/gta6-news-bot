# CLAUDE.md — Kalatay Clips Bot

## Что это
Бот сам делает вертикальные нарезки со стримов Колотая (Kick, канал `kalatay3`) и присылает их пользователю
в Telegram — **без кнопок подтверждения** (только кнопки «куда выложено» ⬜→✅ под каждым роликом,
`telegram.posted_buttons` / `listen_buttons`). На каждый момент — альбом из 3 видео:
- **TikTok**: баннер `assets/banners/tiktok.mp4` + описание (копируется тапом), хук и 3 запасных, оценка, таймкод;
- **Instagram Reels**: баннер `assets/banners/instagram.mp4` + описание;
- **YouTube Shorts**: запикан мат (Whisper) + название, список пиков для проверки на слух.
Пользователь сам заливает на площадки. Основа — бот новостей `../gta6-news-bot` (закрыт 28.11.2026).
ТЗ: `docs/SPEC.md`; старые скрипты монтажа — `docs/handoff/`; разбор TikTok — `docs/analysis-tiktok.md`.

## Пользователь
- Учится программировать. Всё, что он видит (ответы, README, комментарии), — по-русски. Объяснять каждый шаг.
- Показывать результат наглядно (видео, раскадровка), а не логи.

## Решения пользователя (28.11.2026)
- GitHub Actions (новый репозиторий), как GTA-бот. Тот же TELEGRAM_BOT_TOKEN, TELEGRAM_ADMIN_ID, GEMINI_API_KEY.
- 15 нарезок в день (с 29.11; было 10). Вариант вертикали A (кроп по лицам), но шире — больше людей в кадре (`edit.crop_w: 810`).
- Видео само ≥ 15 с, + баннер 4,4 с: СТОП-КАДР ровно посередине, на нём баннер со своим звуком, потом видео дальше.
- YouTube — запикивать мат; TikTok/Instagram — без пика. У TikTok и Instagram — разные баннеры.

## Конвейер (`bot/main.py`)
1. `kick.vods()` — записи с `kick.com/api/v2/channels/kalatay3/videos` (HLS 1080p60…160p30). Официальный API записи не даёт.
2. Сигналы: `kick.live_clips()` — клипы зрителей, сделанные ВО ВРЕМЯ эфира (момент = created_at − start_time);
   `media.loudness_track()` — громкость всей записи по секундам (поток 160p) → `moments.loud_peaks()`.
3. `moments.candidates()` — окна ~80 с; каждое: `kick.cut()` 1080p → `transcribe.words()` (faster-whisper medium)
   → `edit.proxy()` 360p → `brain.Brain.judge()` (Gemini смотрит видео + читает расшифровку, JSON: story, hook,
   zoom_at, caption, hooks_alt, tiktok_desc, youtube_title, score, why).
4. `edit.plan()` — резы по паузам между словами и по границам фраз (`phrase_start/phrase_end`), 20–40 с; `state.repeat()` — антиповтор.
5. `edit.render()` — монтаж; `edit.banner()` ×3 (YouTube — с пиком из `edit.bleeps()`); `telegram.album()`.
6. `state.json` — разобранные записи и отправленные моменты (коммитится из Actions).

## Форматы (решение пользователя 28.11.2026)
- **История** с хуком и панчлайном (основной); на панчлайне — пуш-зум, тряска, синтезированный «бум».
- **Серия «часть 1 / часть 2»** — если Gemini видит сильную историю на 45–80 с (`series`, `split_at`),
  `main.split_series()`; часть 1 кончается надписью «ПРОДОЛЖЕНИЕ — ЧАСТЬ 2», часть 2 начинается с конца части 1.
- **Подборки** `bot/compile.py`: «ТОП-5 МОМЕНТОВ С КАЛАТАЕМ» (5 стримов) и «ГАМОС CORE:» (один человек, 2+ стрима).
  Gemini в каждом куске отмечает `beats` (2–5 с, сила 1–10) → копилка `state.beats`; подборка — после каждых
  `formats.comp_every` историй, не больше `comp_per_day` в день. Момент идёт в ролик один раз (`state.taken`).
- **Плашки имён** (`formats.names`) — проба. НЕ делаем: субтитры, короткие ролики без баннера, эдиты под музыку.
- **Чередование стримов** `main.rotation()`: новый стрим через раз, между ними — всё более старые.
- Тест подборки: `python -m bot.main --comp --no-send`.

## Стек
- Python 3.10 локально (.venv), 3.12 в Actions. faster-whisper, google-genai, numpy, httpx, opencv-python-headless **<5**
  (в 5.x нет Haar-каскадов), imageio-ffmpeg, PyYAML.
- ffmpeg: системный в Actions; локально — из imageio-ffmpeg (есть ass, zoompan, chromakey).

## Запуск
- Проверка на одной записи без отправки: `python -m bot.main --vod <id> --max 3 --no-send` → `out/`.
- Боевой: `python -m bot.main` (следит за новыми записями ~5,5 ч). В Actions — `.github/workflows/bot.yml`.
- Инструменты: `tools/tt_stats.py` (статистика TikTok), `tools/contact.py` (раскадровка), `tools/proto_*.py` (первый прототип).

## Правила
- Секреты только из env, никогда в коде/логах/коммитах; значения .env не выводить.
- Только бесплатные тарифы (Gemini free; Whisper локальный).
- OpenCV не открывает пути с кириллицей: кадры через ffmpeg, модели — во временную папку.
- Не проходить капчи за пользователя (TikTok): просить пройти самому.
- Все настройки и промпты — в `config.yaml`. Написание слов (слитно → раздельно) — словарь `spelling`.
- `work/`, `out/` — не в git.
