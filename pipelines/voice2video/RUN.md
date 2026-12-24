# Story2Video — базовый pipeline

Конвейер состоит из шагов: voice запускается отдельным
Docker-контейнером, остальные — локально внутри контейнера `app`
(точка входа — core; команды идут через `docker exec -it app python ...`;
перед запуском контейнер должен быть поднят: `docker compose up -d app`):

1. **voice** — транскрипция аудиофайла в текст с таймкодами
2. **plan** — план границ сегментов (`*-NNN-segment.md` + общий обзор)
3. **visualize** — промпты сцен для генерации изображения и видео
4. **render** — генерация изображений и видео через ComfyUI

Все шаги работают с проектами в директории `projects/`:

```bash
/projects/{имя_проекта}/
```

**Вход:** аудиофайл (mp3, mp4, wav и т.д.)
**Выход:**
- `{basename}-final.mp4` — собранный финальный монтаж с наложенным входным аудио
- `{basename}.fcpxml` — XML для импорта timeline в DaVinchi Resolve или Final Cut Pro


## Build

```bash
./docker/build.sh app voice
```

---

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
./01_voice.sh borzov
```

---

## Шаг 2 — plan_voice.py + visualize.py: сегментация и промпты сцен

**Вход:** `{basename}-voice.md` — транскрипция с таймкодами
**Выход:**
- `{basename}-prompt.md` — системный промпт планирования
- `{basename}-NNN-segment.md` — сегмент: тайминг и голос в нём
- `{basename}-NNN-prompt-image.md` — промпт для Qwen Image 2.1 Turbo
- `{basename}-NNN-prompt-video.md` — промпт для LTX-2.5

`plan_voice.py` запрашивает у LLM план границ сегментов (инструмент `plan`,
валидация и ретраи) и создаёт файлы `*-segment.md`; `visualize.py` описывает
каждый сегмент с контекстом предыдущего и следующего.

Необязательная стилизация: `visualize.py` автоматически ищет файл
`{basename}-style.md` в папке проекта; его содержимое добавляется в
системный промпт раздела `# Стилизация ролика` (между voice.md и
заданием визуализации). Без файла раздела нет.

Промпт-шаги разделены на отдельные скрипты — их можно запускать по частям:

```bash
# План границ сегментов (plan_voice.py)
./02_plan.sh borzov

# Промпты сцен (visualize.py; можно --segment N; файл стиля подхватывается сам)
./03_visualize.sh borzov
```

---

## Шаг 3 — render.py: генерация изображений и видео

**Вход:** папка с MD-файлами сцен (результат шага prompt)
**Выход:** `.png`, `.mp4` файлы + `borzov-001.png`, `borzov-001.mp4` и др.

```bash
./04_render.sh borzov
```

### Режимы

| Режим | Описание |
|-------|----------|
| `all` (по умолчанию) | Генерация изображений → видео → черновик |
| `image` | Только генерация изображений (PNG) |
| `video` | Только генерация видео (MP4) |
| `final` | Генерация final.mp4 и fcpxml файлов |

Если режим не указан — используется `all` (по умолчанию):

```bash
# Все генерации (по умолчанию)
./04_render.sh borzov

# Только изображения
./04_render.sh borzov --mode image

# Только видео
./04_render.sh borzov --mode video

# Только черновик
./04_render.sh borzov --mode final
```

### Seed

Необязательная опция `--seed N` фиксирует seed генератора картинок/видео
(в режимах `image` и `video`, а также в `all`):

```bash
./04_render.sh borzov --mode image --seed 42
./04_render.sh borzov --mode video --seed 42
```

Без `--seed` используется случайный seed на каждый фрагмент.

---

## Полный flow

```bash
# 1. Транскрибируем аудио
./01_voice.sh borzov

# 2. План границ сегментов
./02_plan.sh borzov

# 3. Промпты сцен
./03_visualize.sh borzov

# 4. Генерируем (по умолчанию: image + video + final)
./04_render.sh borzov
```
