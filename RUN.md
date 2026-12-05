# Story2Video — запуск конвейера

Конвейер состоит из трёх шагов, каждый запускается в своём Docker-контейнере:

1. **voice** — транскрипция аудиофайла в текст с таймкодами
2. **prompt** — разбиение транскрипции на видеосцены с промптами для генерации
3. **render** — генерация изображений и видео через ComfyUI

Все шаги работают с проектами в директории `projects/`:

```bash
/projects/{имя_проекта}/
```

## Build

```bash
docker compose build
```

## Переменные окружения

Перед запуском убедитесь, что `.env` настроен. Пример в `.env.dist`:

```bash
COMFY_URL=http://192.168.2.70:8188
OPENAI_BASE_URL=https://litellm.airouter.local:8888/v1
OPENAI_API_KEY=<ключ>
OPENAI_MODEL=qwen4
```

---

## Шаг 1 — voice.py: транскрипция аудио

**Вход:** аудиофайл (mp3, mp4, wav и т.д.)
**Выход:** `{basename}-voice.md` — транскрипция с таймкодами

```bash
docker compose run --rm voice /projects/borzov/borzov.mp3
```

---

## Шаг 2 — prompt.py: разбиение на сцены

**Вход:** `{basename}-voice.md` — транскрипция с таймкодами
**Выход:**
- `{basename}-NNN-prompt-image.md` — промпт для Qwen Image 2.1 Turbo
- `{basename}-NNN-prompt-video.md` — промпт для LTX-2.5

```bash
docker compose run --rm prompt /projects/borzov/borzov-voice.md
```

---

## Шаг 3 — render.py: генерация изображений и видео

**Вход:** папка с MD-файлами сцен (результат шага prompt)
**Выход:** `.png`, `.mp4` файлы + `borzov-001.png`, `borzov-001.mp4` и др.

```bash
docker compose run --rm render /projects/borzov
```

### Режимы

| Режим | Описание |
|-------|----------|
| `all` (по умолчанию) | Генерация изображений → видео → черновик |
| `image` | Только генерация изображений (PNG) |
| `video` | Только генерация видео (MP4) |
| `draft` | Только черновик (прогон без генерации) |

Если режим не указан — используется `all` (по умолчанию):

```bash
# Все генерации (по умолчанию)
docker compose run --rm render /projects/borzov

# Только изображения
docker compose run --rm render /projects/borzov image

# Только видео
docker compose run --rm render /projects/borzov video

# Только черновик
docker compose run --rm render /projects/borzov draft
```

---

## Полный flow

```bash
# 1. Транскрибируем аудио
docker compose run --rm voice /projects/borzov/borzov.mp3

# 2. Разбиваем на сцены
docker compose run --rm prompt /projects/borzov/borzov-voice.md

# 3. Генерируем (по умолчанию: image + video + draft)
docker compose run --rm render /projects/borzov
```
