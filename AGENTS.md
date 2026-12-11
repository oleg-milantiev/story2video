# AGENTS.md

Руководство для агентов и разработчиков, работающих с этим репозиторием.

## Что это

**story2video** — конвейер генерации музыкальных клипов и видеороликов из
аудио: анализ музыкальной структуры, транскрипция вокала, планирование
визуальных сцен через LLM и рендер изображений/видео через ComfyUI.

Каждый шаг конвейера — отдельный Docker-контейнер
(`docker compose run --rm <service> ...`), данные/projects монтируются
в контейнеры как `/projects`.

## Пайплайны

Два готовых пайплайна в `pipelines/` (скрипты + подробный `RUN.md`):

- **music2video**: `00_music` → `01_voice` → `02_prompt` → `03_render`
  (анализ mp3 + демикс → транскрипция вокала → промпты сцен → рендер);
- **voice2video**: `01_voice` → `02_prompt` → `03_render`.

Запуск: `./pipelines/music2video/00_music.sh borzov` и т.д.

## Ключевые файлы

| Путь | Роль |
|------|------|
| `docker/prompt/app/plan_music.py` | Генерирует системный промпт из `music/struct/{name}.json` (структура трека, сетка долей/тактов). Вызывается в шаге `02_prompt.sh` пайплайна music2video |
| `docker/prompt/app/plan_voice.py` | Генерирует системный промпт из `{name}-voice.md` без музыкального анализа (границы по строкам транскрипции). Вызывается в шаге `02_prompt.sh` пайплайна voice2video |
| `docker/prompt/app/segmentation.py` | Двухэтапная генерация: (1) план границ сегментов → `{name}-segments.json`, (2) в цикле описание каждого сегмента с инкрементом контекста → MD-фрагменты сцен |
| `docker/voice/voice.py` | faster-whisper: транскрипция вокальной дорожки в `{name}-voice.md` |
| `docker/render/render.py` | Читает MD-фрагменты, генерирует PNG (Qwen Image 2.1 Turbo) и MP4 (LTX-2.5) через ComfyUI, собирает draft.mp4 и FCPXML |
| `docker/music/` | Образ AllInOne music analyzer (внешний, `olegmilantiev/allinone-music-cpu`) |
| `docker-compose.yml` | Сервисы `music`, `voice`, `prompt`, `render`; `.env` обязателен (см. `.env.dist`) |
| `prompt/low-details-no-zoom.md` | Альтернативный системный промпт для voice2video |

## Данные проекта

```
projects/{name}/
├── {name}.mp3                 # входное аудио
├── {name}-voice.md            # транскрипция с таймкодами
├── music/
│   ├── struct/{name}.json     # музыкальная структура (AllInOne)
│   └── demix/htdemucs/{name}/{vocals,bass,drums,other}.wav
├── {name}-NNN-prompt-image.md # промпт кадра (результат segmentation.py)
├── {name}-NNN-prompt-video.md # промпт видео
├── {name}-NNN.png / .mp4      # результат рендера
├── {name}-draft.mp4           # черновой монтаж
└── {name}.fcpxml              # timeline для Resolve/FCP
```

## Контракты форматов (важно не ломать)

1. **Два tool-вызова, два этапа** (схемы в `docker/prompt/app/segmentation.py`):
   - `plan` — этап 1: план границ `{segments: [{start, end}]}`, без
     описаний; сохраняется в `{basename}-segments.json`;
   - `fragment` — этап 2: описание одного сегмента, поля
     `start, end, inote, iprompt, vnote, vprompt`. Границы сегмента
     диктует план — модель их перезаписывает.
   Разделение промптов: `plan_music.py` / `plan_voice.py` генерируют
   промпт ТОЛЬКО для этапа 1 (план границ); описание `fragment` и
   режиссёрские правила этапа 2 живут в `segmentation.py` (константа
   `FRAGMENT_TASK` рядом с `TOOL_SCHEMA`) и приклеиваются к системному
   промпту только для запросов этапа 2.
2. **voice.md приклеивается в конец системного промпта**
   (`segmentation.py`: `system_prompt = f"{base}\n\n{voice_md}"`). Поэтому
   секция `# ТРАНСКРИПЦИЯ ПЕСНИ` в генерируемом промпте должна
   оставаться последней. Для этапа 2 к системному промпту добавляется
   `FRAGMENT_TASK` уже ПОСЛЕ voice.md.
3. **MD-фрагменты** — заголовки `## Prompt — Qwen Image 2.1 Turbo` /
   `## Prompt — LTX-2.5` жёстко парсятся регуляркой в `render.py`.
   Тайминг — единственный, в скобках `[HH:MM:SS.mmm - HH:MM:SS.mmm | …]`,
   живёт в секции `## Time` (первое скобочное совпадение в файле
   `-prompt-video.md` и читает render.py; в `## Description` тайминга
   быть не должно). Имена файлов: `{basename}-{NNN}-prompt-{image|video}.md`.
4. **music/struct/{name}.json** — выход AllInOne: `bpm`, `beats`,
   `downbeats`, `beat_positions`, `segments[{start,end,label}]`.
   Парсер в `plan_music.py` должен терпимо реагировать
   на отсутствие полей.

## Соглашения

- Комментарии, сообщения об ошибках и промпты — **на русском**;
  промпты для генераторов (`iprompt`, `vprompt`) — **на английском**.
- Python: type hints, `pathlib`, обработка ошибок через `ValueError`
  с русскими сообщениями в CLI-скриптах.
- Все временные значения в секундах, округление до 3 знаков.
- Скрипты пайплайнов — POSIX `sh`, без bash-измов.

## Проверка изменений

- `docker/prompt/app/plan_music.py` можно запускать локально
  без Docker: `python3 docker/prompt/app/plan_music.py
  projects/{name}/music/struct/{name}.json -o /tmp/prompt.md`.
- Остальные шаги — только через `docker compose run` (нужны образы,
  GPU/ComfyUI, `.env`).
- Репозиторий не содержит тестов; проверка — прогон пайплайна на
  существующем проекте `projects/borzov/`.

## Известные нюансы

- `docker/prompt/app/segmentation.py`: запросы к LLM **непотоковые** (`create()` без
  `stream`); этап 2 — это N+1 последовательных запросов (план + по одному
  на сегмент), каждый может быть долгим; `max_tokens` не задан (решение
  проекта). Перевод на stream — в TODO.md.
- Дефолтный тайм-аут OpenAI SDK — 600 с на попытку (`max_retries=2`);
  при долгой генерации это может резать запрос. Явный `timeout` клиенту
  не передаётся.
- `pipelines/music2video/01_voice.sh` перекладывает результат
  транскрипции в корень проекта — пути захардкожены относительно `$1`.
- Образ music analyzer тянет большой torch; при изменениях в
  `docker/music/Dockerfile` пересборка долгая.