# story2video

Автоматический конвейер генерации видео по текстовому сценарию или аудиоозвучке.

## Структура проекта

```
├── docker-compose.yml    # Оркестрация трёх шагов конвейера
├── docker/               # Docker-образы для каждого этапа
│   ├── voice/            # Транскрипция аудио → текст с таймкодами (CPU)
│   ├── prompt/           # Текст → MD-фрагменты для генерации (LLM)
│   └── render/           # MD-фрагменты → видео + FCPXML (ComfyUI)
├── projects/             # Папки с проектами (монтируются в контейнеры)
├── prompt/               # Системные промпты для LLM
├── RUN.md                # Подробная инструкция по запуску
└── TODO.md
```

## Зависимости

- Docker + Docker Compose
- `.env` — переменные окружения (COMFY_URL, OPENAI_API_KEY и т.д.)

## Полный пайплайн

Конвейер состоит из трёх независимых Docker-контейнеров:

```
voice → prompt → render
```

### Шаг 1: Подготовка аудио

Конвертируем OGG (или другой формат) из Telegram-голосового в MP3:

```bash
ffmpeg -i dir/input.ogg dir/projects/borzov/borzov.mp3
```

### Шаг 2: Транскрипция

```bash
docker compose build
docker compose run --rm voice /projects/borzov/borzov.mp3
```

**Результат:** `{name}-voice.md` — транскрипция с таймкодами.

Модель: `large-v3-turbo` (CPU, int8, 8 потоков).

### Шаг 3: Разбиение на видеосцены

```bash
docker compose run --rm prompt /projects/borzov/borzov-voice.md
```

**Результат** в `dir/projects/borzov/`:

| Файл | Описание |
|------|----------|
| `{name}-001-prompt-image.md` | Промпт для Qwen Image 2.1 Turbo (первый кадр) |
| `{name}-001-prompt-video.md` | Промпт для LTX-2.5 (анимация) |
| `{name}-002-prompt-image.md` | Следующий фрагмент... |
| `{name}-002-prompt-video.md` | ... |

Каждый MD-файл содержит:
- Голосовой фрагмент
- Описание сцены с таймингом `[ЧЧ:ММ:СС.мс - ЧЧ:ММ:СС.мс | X.XX sec]`
- Промпт для генерации

LLM-модель настраивается через `.env`:

| Переменная | По умолчанию | Описание |
|------------|--------------|----------|
| `OPENAI_BASE_URL` | — | URL LLM-сервера |
| `OPENAI_MODEL` | `qwen4` | Модель |
| `OPENAI_API_KEY` | — | API-ключ |

### Шаг 4: Рендеринг видео

```bash
docker compose run --rm render /projects/borzov
```

Режимы работы:

| Режим | Описание |
|-------|----------|
| `all` | Генерация изображений → видео → склейка (по умолчанию) |
| `image` | Только генерация изображений через Qwen Image 2.1 Turbo |
| `video` | Только генерация видео через LTX-2.5 |
| `draft` | Только склейка из существующих MP4-фрагментов |

#### Что происходит на каждом этапе:

**Image:** Для каждого фрагмента:
1. Генерация PNG через ComfyUI → `{name}-NNN.png`
2. Загрузка изображения в ComfyUI input/

**Video:** Для каждого фрагмента:
1. Image-to-video генерация через ComfyUI (LTX-2.5) → `{name}-NNN.mp4`

**Draft:** Склеивание фрагментов:
1. Извлечение видеодорожки из каждого MP4 с точным таймингом
2. Добавление padding между сегментами (кадры запаса)
3. Конкатенация видеосегментов
4. Наложение звуковой дорожки из `{name}.mp3`

### Итоговый результат

```
projects/borzov/borzov-001.png   # Первый кадр
projects/borzov/borzov-001.mp4   # Анимированный фрагмент
projects/borzov/borzov-draft.mp4 # Готовое видео с озвучкой
projects/borzov/borzov.fcpxml    # Файл для Final Cut Pro
```

FCPXML содержит:
- Все видеосегменты на таймлайне
- Аудиодорожку из MP3
- Метаданные о длительности и разрешении

Открывается в DaVinci Resolve, Final Cut и т.п.

## Переиспользование

- Если PNG уже существуют, `render.py image` прерывается — нужно удалить или переименовать
- Режим `draft` работает без ComfyUI — только склейка из готовых MP4
- Можно запускать отдельные этапы, передав аргумент:
  ```bash
  docker compose run --rm render /projects/borzov image
  docker compose run --rm render /projects/borzov video
  docker compose run --rm render /projects/borzov draft
  ```

## Примечания

- Все скрипты используют ffmpeg для обработки видео
- LTX-2.5 генерирует видео на основе первого кадра (image-to-video)
- Продолжительность каждой сцены: 3–10 секунд
- Частота кадров 25 fps
- Разрешение корректируется до чётного
- ComfyUI должен быть запущен на хосте (указывается в `COMFY_URL`)
