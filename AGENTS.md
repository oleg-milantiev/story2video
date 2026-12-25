# AGENTS.md

Руководство для агентов и разработчиков, работающих с этим репозиторием.

## Что это

**story2video** — конвейер генерации музыкальных клипов и видеороликов из
аудио: анализ музыкальной структуры, транскрипция вокала, планирование
визуальных сцен через LLM и рендер изображений/видео через ComfyUI.

Конвейер работает в едином контейнере `app` (образ `olegmilantiev/s2v-app`):
точка входа контейнера — core (HTTP-ядро, порт 7979), а prompt/render/tui
запускаются внутри контейнера локально (`docker exec -it app python
/app/...`). Тяжёлые шаги — music (анализ mp3) и voice (транскрипция) —
остаются отдельными контейнерами (`docker compose run --rm music|voice ...`);
для их запуска из TUI/core в контейнере app смонтирован docker.sock.
Данные/projects монтируются в контейнеры как `/projects`.

## Пайплайны

Два готовых пайплайна в `pipelines/` (скрипты + подробный `RUN.md`):

- **music2video**: `00_music` → `01_voice` → `02_plan` → `03_segwav` →
  `04_characters` → `05_visualize` → `06_review` → `07_render`
  (анализ mp3 + демикс → транскрипция вокала → план границ сегментов →
  сегментация mp3 → персонажи → промпты сцен → review промптов
  (необязательно) → рендер);
- **voice2video**: `01_voice` → `02_plan` → `03_visualize` → `04_render`.

Шаги промптов разделены на отдельные скрипты — их чаще всего нужно
запускать по частям; каждый принимает имя проекта и пробует дополнительные
аргументы (`--segment` и т.д.).

Запуск: `./pipelines/music2video/00_music.sh borzov` и т.д.

## Ключевые файлы

| Путь | Роль |
|------|------|
| `app/prompt/plan_music.py` | Из `music/struct/{name}.json` генерирует системный промпт, затем запрашивает у LLM план границ сегментов и создаёт `{name}-NNN-segment.md` (место сегмента в композиции и озвучке + музыкальные детали) и общий обзор `{name}-000-segment.md`. Этап `02_plan.sh` пайплайна music2video. |
| `app/prompt/plan_voice.py` | Из `{name}-voice.md` без музыкального анализа генерирует промпт, план границ, `{name}-NNN-segment.md` (место сегмента в озвучке) и общий обзор `{name}-000-segment.md`. Вызывается в шаге `02_plan.sh` пайплайна voice2video |
| `app/prompt/visualize.py` | Итерируется по `*-segment.md` (общий обзор из `*-000-segment.md` + текущий + контекст предыдущего и следующего) и описывает каждый сегмент: MD-фрагменты сцен с промптами. Автоматически подхватывает `{basename}-style.md` (если есть) — добавляется в системный промпт разделом `# Стилизация ролика` |
| `app/prompt/review.py` | Review-режим промптов сегментов: цикл по всем сегментам, каждый `*-NNN-prompt-image.md` / `*-NNN-prompt-video.md` перерабатывается со знанием всего клипа — в системном промпте полное текущее состояние проекта (обзор, voice.md, стиль, персонажи, все segment.md и все image/video-промпты); тот же инструмент `fragment`, строго один проход, промпт пересобирается из обновлённых файлов после каждой правки; сцена без противоречий не меняется (идемпотентность); перед запуском все image/video.md копируются в `{folder}/review-{NN}` (бэкап до правок). Шаг `06_review.sh` |
| `app/prompt/llm.py` | Общая библиотека: клиент OpenAI, разбор voice.md, схема/валидация/ретраи инструмента `plan` (включая проверку разнообразия длительностей и детерминированный fallback), описание пересечения сегмента с голосом |
| `docker/voice/voice.py` | faster-whisper: транскрипция вокальной дорожки в `{name}-voice.md` |
| `app/prompt/characters.py` | Генератор персонажей: из `{basename}-000-segment.md` (и voice.md, если есть) находит персонажей, чья линия проходит через всё повествование (не более 9), затем для каждого отдельным запросом (инструменты `character` / `image_prompt` в `llm.py`) получает визуальное описание на русском (лицо, причёска, одежда — для человека; порода, окрас — для животного; марка, цвет — для транспорта) и добавляет в файл раздел «Image Prompt» — промпт на английском для Qwen Image. Создаёт `{basename}-character-{N}.md` — описания для консистентности ролика. `{basename}-style.md` (если есть) подхватывается автоматически — добавляется в системный промпт всех трёх этапов разделом `# Стилизация ролика` |
| `app/render/render.py` | Оркестратор рендеринга: CLI и диспетчер режимов (~170 строк). Читает MD-фрагменты, генерирует PNG (Qwen Image 2.1 Turbo) и MP4 (LTX-2.5 или Pika H3) через ComfyUI, собирает final.mp4 и FCPXML. Логика режимов — в пакете `app/render/renderlib/`: `fragments.py` (разбор MD: промпты, тайминги, поиск файлов), `media.py` (ffprobe-пробники), `fcpxml.py` (генерация FCPXML), `final.py` (финальный монтаж), `slideshow.py` (слайдшоу из png), `character.py`, `image.py`, `edit.py`, `video.py` (генерация через comfy-адаптеры). Режим — опция `--mode`: `all` (по умолчанию), `image`, `video`, `final` (только монтаж), `slideshow` (слайдшоу из готовых `{basename}-NNN.png` по таймингам сегментов поверх оригинального MP3, даёт `{basename}-slideshow.mp4` + `{basename}-slideshow.srt` с титрами — имя png-файла без расширения на время каждого сегмента, вшитые дорожкой `mov_text`; генерацию видео не выполняет), `character` (из всех `{basename}-character-N.md`: начальный кадр `{basename}-character-N.png` через Qwen Image text-to-image по разделу «Image Prompt», затем через Qwen Image edit поверх начального кадра — close look `{basename}-character-N-close.png` (лицо у человека, характерная крупная деталь у остальных типов) и виды сбоку/сзади `-side.png` / `-back.png`; готовые файлы пропускаются). Необязательный `--engine {ltx,pika}` — движок генерации видео (по умолчанию ltx; pika — кадр первым изображением + сегментный wav аудио-референсом, если найден; имеет значение только в `video`/`all`). Необязательный `--seed` (int) — фиксирует seed генератора картинок/видео в режимах `image` и `video` (и в `all`) |
| `docker/music/` | Образ AllInOne music analyzer (внешний, `olegmilantiev/allinone-music-cpu`) |
| `docker/music/app/segmentation.py` | Сегментация входного mp3 по границам из `{name}-NNN-segment.md`: для каждого сегмента запускает ffmpeg и создаёт `{name}-NNN.wav` нужной длины (для pika_h3 как reference audio). Единственный параметр — имя папки в `projects`. Шаг `03_segwav.sh`; в образ копируется (`COPY ./app/ /app/app/`), для отладки смонтирован volume в `docker-compose.yml` |
| `app/tui/app.py` | TUI-приложение на Textual (заглушка, интерфейс в разработке); хоткей выхода — `Ctrl+Q` (привязан в `BINDINGS`, отображается в `Footer`) |
| `docker-compose.yml` | Сервисы `app`, `music`, `voice`. `app` — образ `olegmilantiev/s2v-app` (корень `app/`): core как точка входа контейнера, prompt/render/tui локально через `docker exec -it app python /app/...`; docker.sock и docker CLI/compose в контейнере — для запуска music/voice. `music`/`voice` — отдельные образы с Docker Hub; `.env` обязателен (см. `.env.dist`) |
| `pipelines/*/RUN.md` | Подробные инструкции по запуску пайплайнов |
| `run.sh` | Запуск TUI в корне проекта: `./run.sh` (нужен интерактивный терминал) |

## Данные проекта

```
projects/{name}/
├── {name}.mp3                 # входное аудио
├── {name}-voice.md            # транскрипция с таймкодами
├── music/
│   ├── struct/{name}.json     # музыкальная структура (AllInOne)
│   └── demix/htdemucs/{name}/{vocals,bass,drums,other}.wav
├── {name}-000-segment.md      # общий обзор: композиция и озвучка (plan_*.py)
├── {name}-NNN-segment.md      # сегмент: место в композиции и озвучке, музыкальные детали (plan_*.py)
├── {name}-style.md            # стилизация ролика (необязательно; создаётся
│                             # диалогом TUI, подхватывается visualize.py
│                             # автоматически)
├── {name}-NNN-prompt-image.md # промпт кадра (результат visualize.py)
├── {name}-NNN-prompt-video.md # промпт видео
├── {name}-character-{N}.md    # описание персонажа + раздел «Image Prompt»
│                             # (characters.py; для консистентности ролика)
├── {name}-character-{N}.png   # начальный кадр персонажа (render.py --mode
│                             # character); -close.png — close look,
│                             # -side.png / -back.png — виды сбоку и сзади
├── {name}-NNN.wav              # аудиофрагмент сегмента (segmentation.py;
│                             # music2video, для pika_h3 reference audio)
├── {name}-NNN.png / .mp4      # результат рендера
├── {name}-final.mp4           # финальный монтаж
└── {name}.fcpxml              # timeline для Resolve/FCP
```

## Контракты форматов (важно не ломать)

1. **Два tool-вызова, два этапа** (схема `plan` — в `app/prompt/llm.py`,
   схема `fragment` — в `app/prompt/visualize.py`):
   - `plan` — этап 1: план границ `{segments: [{start, end}]}`, без
     описаний; выполняет `request_plan()` в `llm.py` (вызывается из
     `plan_music.py` / `plan_voice.py`); результат — файлы
     `{basename}-NNN-segment.md`, общий обзор — `{basename}-000-segment.md`.
     План проверяется на валидность и разнообразие длительностей
     (монотонный план — не более `MAX_UNIFORM_RATIO` сегментов почти
     одинаковой длины); после исчерпания ретраев соседние одинаковые
     сегменты объединяются детерминированно (`merge_uniform_segments`);
   - `fragment` — этап 2: описание одного сегмента, поля
     `start, end, inote, iprompt, vnote, vprompt`. Границы сегмента
     диктует segment.md — модель их перезаписывает.
   Разделение промптов: `plan_music.py` / `plan_voice.py` генерируют
   промпт ТОЛЬКО для этапа 1 (план границ); описание `fragment` и
   режиссёрские правила этапа 2 живут в `visualize.py` (константа
   `VISUALIZE_TASK` рядом с `TOOL_SCHEMA`) и приклеиваются к системному
   промпту только для запросов этапа 2.
2. **voice.md приклеивается в конец системного промпта**
   (`plan_music.py` / `plan_voice.py` / `visualize.py`:
   `system_prompt = f"{base}\n\n{voice_md}"`). Поэтому
   секция `# ТРАНСКРИПЦИЯ ПЕСНИ` в генерируемом промпте должна
   оставаться последней. Для этапа 2 к системному промпту добавляется
   `VISUALIZE_TASK` уже ПОСЛЕ voice.md; между voice.md и
   `VISUALIZE_TASK` может стоять необязательный раздел
   `# Стилизация ролика` (файл `{basename}-style.md` в папке проекта,
   ищется автоматически; если файла нет или он пуст — раздела нет).
3. **MD-фрагменты** — заголовки `## Prompt — Qwen Image 2.1 Turbo` /
   `## Prompt — LTX-2.5` жёстко парсятся регуляркой в `renderlib/fragments.py`.
   Тайминг — единственный, в скобках `[HH:MM:SS.mmm - HH:MM:SS.mmm | …]`,
   живёт в секции `## Time` (первое скобочное совпадение в файле
   `-prompt-video.md` и читает render.py; в `## Description` тайминга
   быть не должно). То же правило для `## Time` в `*-segment.md`:
   тайминг сегмента читает `visualize.py` (`llm.parse_time_header`).
   Имена файлов: `{basename}-{NNN}-segment.md`,
   `{basename}-{NNN}-prompt-{image|video}.md`.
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

## TUI-приложение (app/)

Запуск (нужен интерактивный терминал, TTY):

```sh
./run.sh
```

Сборка образа: `./app/build.sh [--push]`.
Код смонтирован в контейнер как volume (`./app:/app`),
поэтому правки `app.py` подхватываются без пересборки образа —
достаточно перезапустить `./run.sh`.

### Кнопки действий и стилизация

Кнопки конвейера строятся из состояния проекта (`project.pipeline_buttons`),
команды — из реестра `actions.ACTION_HANDLERS`. Действия, зависящие от
внешних сервисов, проверяют доступность при клике (кнопка активна, но без
сервиса показывается danger-уведомление и запуск не происходит):
`segment` / `prompts` — LLM (`services.check_llm`), `render` — ComfyUI
(`services.check_comfy`).

Для кнопки «Промпты» перед запуском открывается модалка `dialogs.StyleDialog`
(TextArea + кнопки «Отправить» / «Отмена», предзаполнена содержимым
`{name}-style.md`, если файл есть). Отправленный текст сохраняется в
`projects/{name}/{name}-style.md` — артефакт проекта, который
`visualize.py` подхватывает автоматически (файл ищется в папке проекта);
пустой текст удаляет файл; отмена — запуск не выполняется.

### Скриншоты TUI из агента

У приложения нет TTY в агентной сессии, поэтому скриншоты снимаются
headless через встроенный тестовый драйвер Textual (`App.run_test()`).
Контейнер `app` должен быть запущен (`docker compose up -d app`):

```sh
docker exec app sh -c 'cd /app/tui && python -c "
import asyncio, app

async def main():
    a = app.TuiApp()
    async with a.run_test(size=(100, 10)) as pilot:   # размер экрана в символах
        await pilot.pause()
        strips = a.screen._compositor.render_strips()
        for line in strips:
            print(''.join(seg.text for seg in line))
        # действия: нажатия клавиш, клики
        # await pilot.press('ctrl+q')

asyncio.run(main())
"'
```

- `run_test(size=(cols, rows))` — эмулирует терминал заданного размера;
  без явного размера экран получается узким (48 символов), поэтому
  подвал может обрезаться.
- `await pilot.pause()` — дождаться перерисовки перед захватом.
- `a.screen._compositor.render_strips()` — текст кадра построчно
  (приватный API, проверен на textual 8.x).
- `await pilot.press('ctrl+q')` и т.п. — эмуляция клавиш для проверки
  биндингов; в конце теста лучше нажимать выход, иначе контекст
  `run_test` закрывает приложение принудительно.
- Полный «скриншот» как картинку headless-режим не отдаёт; для
  визуальной проверки нужен реальный терминал (`./run.sh`).

## Проверка изменений

- `app/prompt/plan_music.py` и `plan_voice.py` можно запускать
  локально без Docker в режиме только промпта:
  `python3 app/prompt/plan_music.py projects/{name}/music/struct/{name}.json -o /tmp/prompt.md --prompt-only`
  или `python3 app/prompt/plan_voice.py projects/{name}/{name}-voice.md -o /tmp/prompt.md --prompt-only`
  (импорт openai ленивый, модуль не нужен). С сегментацией
  (`--prompt-only` не задан) — только в контейнере `app`
  (`docker exec -it app python ...`, нужен доступ к LLM).
- Остальные шаги — только в контейнере `app` или через `docker compose run`
  для music/voice (нужны образы, GPU/ComfyUI, `.env`).
- `docker/music/app/segmentation.py` не требует LLM и GPU — проверяется
  прогоном на существующем проекте: `docker compose run --rm music python
  /app/app/segmentation.py woman` (ожидается `{name}-NNN.wav` для каждого
  `*-NNN-segment.md`; длительность wav сверяется с таймингом сегмента).
- Репозиторий не содержит тестов; проверка — прогон пайплайна на
  существующем проекте `projects/borzov/`.
- Изменения TUI проверяются headless-прогоном через `run_test()`
  (см. раздел «TUI-приложение»): рендер строк экрана, эмуляция
  клавиш, проверка биндингов — всё внутри контейнера `app` (`docker exec`).

## Известные нюансы

- Режимы `image`/`video`/`all` в `render.py` поддерживают кооперативную
  остановку по клавише `q` / `й` (та же клавиша в русской раскладке;
  читается из stdin потоком в `renderlib/control.py`): текущий сегмент
  дорендеривается, затем скрипт выходит (в `all` — пропуская оставшиеся
  фазы/монтаж). Работает только при наличии stdin (например,
  `docker exec -it`); без TTY кнопка отключена. Comfy-библиотека не
  модифицируется.

- Запросы к LLM **непотоковые** (`create()` без `stream`): этап плана —
  1 запрос с ретраями (`llm.request_plan`), этап визуализации — N
  последовательных запросов (`visualize.py`), каждый может быть долгим;
  `max_tokens` не задан (решение проекта). Перевод на stream — в TODO.md.
- Дефолтный тайм-аут OpenAI SDK — 600 с на попытку (`max_retries=2`);
  при долгой генерации это может резать запрос. Явный `timeout` клиенту
  не передаётся.
- Шаг `03_segwav.sh` пайплайна music2video запускает сегментацию
  (`docker compose run --rm music python /app/app/segmentation.py $1`).
  Сегментация опирается только на `*-segment.md` и mp3, поэтому её можно
  запускать отдельно и без свежего этапа планирования.
- LLM-эндпоинт задаётся `OPENAI_BASE_URL` в `.env` (сейчас
  `litellm.okkam.group:8888`); для сервиса `app` в
  `docker-compose.yml` прописан `extra_hosts`
  `litellm.okkam.group:192.168.2.70` — без него контейнер не резолвит
  хост.
- В `07_render.sh` пайплайна music2video движок видео по умолчанию
  `--engine=pika` (форма с `=`, флаг идёт перед позиционным аргументом
  folder; пользовательский `--engine ltx` в аргументах перетирает его —
  argparse берёт последнее значение). Режим передаётся опцией `--mode`,
  не позиционным аргументом.
- LTX недогенерирует видео чуть короче запрошенной длительности,
  поэтому видео генерируется с запасом (`DURATION_MARGIN`), а излишек
  подрезается на этапе `final` (renderlib/final.py) по таймингам таймлайна.
- `pipelines/music2video/01_voice.sh` перекладывает результат
  транскрипции в корень проекта — пути захардкожены относительно `$1`.
- Образ music analyzer тянет большой torch; при изменениях в
  `docker/music/Dockerfile` пересборка долгая.