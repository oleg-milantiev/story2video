# Music2Video — pipeline генерации видео с учётом музыкальной схемы

Конвейер состоит из шагов: music/voice запускаются отдельными
Docker-контейнерами, остальные — локально внутри контейнера `app`
(точка входа — core; команды идут через `docker exec -it app python ...`;
перед запуском контейнер должен быть поднят: `docker compose up -d app`):

0. **music** — анализ структуры входного mp3, демикс (выделение голоса и инструментов)
1. **voice** — транскрипция аудиофайла голоса в текст с таймкодами
2. **plan** — план границ сегментов (`*-NNN-segment.md` + общий обзор)
3. **segwav** — сегментация mp3 на wav-фрагменты (для pika-референсов)
4. **characters** — описания персонажей (необязательно)
5. **visualize** — промпты сцен для генерации изображения и видео
6. **render** — генерация изображений и видео через ComfyUI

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
./docker/build.sh app music voice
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

## Шаг 0 — music.py: анализ музыкального файла

**Вход:** аудиофайл (mp3, mp4, wav и т.д.)
**Выход:** дерево файлов в `projects/{basename}/music/`:
- `demix/htdemucs/{basename}/{bass,drums,other,vocals}.wav` - демикс компоненты
- `struct/{basename}.json` - музыкальная структура

```bash
./00_music.sh borzov
```

---

## Шаг 1 — voice.py: транскрипция вокальной дорожки

**Вход:** аудиофайл `demix/htdemucs/{basename}/vocals.wav` из шага 0
**Выход:** `{basename}-voice.md` — транскрипция с таймкодами

```bash
./01_voice.sh borzov
```

---

## Шаг 2 — plan_music.py + visualize.py: сегментация и промпты сцен

**Вход:** `music/struct/{basename}.json` — музыкальная структура,
`{basename}-voice.md` — транскрипция с таймкодами
**Выход:**
- `{basename}-prompt.md` — системный промпт планирования
- `{basename}-NNN-segment.md` — сегмент: музыкальные детали и голос
- `{basename}-NNN.wav` — аудиофрагмент сегмента (segmentation.py)
- `{basename}-NNN-prompt-image.md` — промпт для Qwen Image 2.1 Turbo
- `{basename}-NNN-prompt-video.md` — промпт для LTX-2.5

`plan_music.py` запрашивает у LLM план границ сегментов (инструмент `plan`,
валидация и ретраи) и создаёт файлы `*-segment.md`; затем выполняется
сегментация входного mp3 (`segmentation.py` в контейнере `music`) и
`visualize.py` описывает каждый сегмент с контекстом предыдущего и следующего.

**Сегментация mp3** (`docker/music/app/segmentation.py`): по границам из
`{basename}-NNN-segment.md` нарезает входной mp3 на wav-фрагменты
`{basename}-NNN.wav` (ffmpeg в контейнере `music`). Пригодятся для передачи
фрагмента в pika_h3 как reference audio. Запускается отдельно:

```bash
docker compose run --rm music python /app/app/segmentation.py borzov
```

Необязательная стилизация: `visualize.py` автоматически ищет файл
`{basename}-style.md` в папке проекта; его содержимое добавляется в
системный промпт раздела `# Стилизация ролика` (между voice.md и
заданием визуализации). Без файла раздела нет.

Промпт-шаги разделены на отдельные скрипты — их можно запускать по частям:

```bash
# План границ сегментов (plan_music.py)
./02_plan.sh borzov

# Сегментация mp3 (segmentation.py, контейнер music)
./03_segwav.sh borzov

# Персонажи (characters.py, необязательно)
./04_characters.sh borzov

# Промпты сцен (visualize.py; можно --segment N; файл стиля подхватывается сам)
./05_visualize.sh borzov

# Review промптов со знанием всего клипа (review.py; можно --segment N)
./06_review.sh borzov
```

### Персонажи (необязательно, но полезно для консистентности)

`characters.py` анализирует `{basename}-000-segment.md` (композиция и
озвучка), находит персонажей, чья линия проходит через всё повествование
(не более 9), и для каждого создаёт `{basename}-character-{N}.md`:
визуальное описание на русском (лицо, причёска, одежда — для человека;
порода, окрас — для животного; марка, цвет — для транспорта и т.п.) и
раздел «Image Prompt» — промпт на английском для Qwen Image (общий план,
нейтральный фон, равномерное освещение, спереди-сбоку). Изображения
персонажей генерирует `render.py --mode character` (см. шаг 3):
начальный кадр, close look и виды сбоку/сзади.

```bash
./04_characters.sh borzov # или: docker exec -it app python /app/prompt/characters.py /projects/borzov
```

### Review промптов (необязательно, но полезно для консистентности клипа)

`review.py` проходит по всем сегментам и перерабатывает каждый
`*-NNN-prompt-image.md` / `*-NNN-prompt-video.md` со знанием всего
клипа: в системном промпте — полное текущее состояние проекта
(обзор, voice.md, стилизация, персонажи, все segment.md и все уже
готовые image/video-промпты). Используется тот же инструмент
`fragment`, что и при создании. После каждой правки файлы записываются
на диск, а система промпт пересобирается из обновлённых файлов —
следующий сегмент видит уже исправленное состояние. Строго один
проход; для второго перезапустите скрипт. Сцена без противоречий
остаётся без изменений (идемпотентность). Перед запуском все
image/video.md копируются в папку `{проект}/review-{NN}` — бэкап
до правок.

```bash
./06_review.sh borzov # или: docker exec -it app python /app/prompt/review.py /projects/borzov --prompt /projects/borzov/borzov-prompt.md
```

---

## Шаг 3 — render.py: генерация изображений и видео

**Вход:** папка с MD-файлами сцен (результат шага prompt)
**Выход:** `.png`, `.mp4` файлы + `borzov-001.png`, `borzov-001.mp4` и др.

```bash
./07_render.sh borzov
```

### Режимы

| Режим | Описание |
|-------|----------|
| `all` (по умолчанию) | Генерация изображений → видео → черновик |
| `image` | Только генерация изображений (PNG) |
| `video` | Только генерация видео (MP4) |
| `final` | Генерация final.mp4 и fcpxml файлов |
| `slideshow` | Слайдшоу из готовых `{basename}-NNN.png` поверх MP3 |
| `character` | Изображения персонажей из `{basename}-character-N.md`: начальный кадр `{basename}-character-N.png` (Qwen Image t2i), close look `-close.png` и виды `-side.png` / `-back.png` (Qwen Image edit поверх начального кадра) |

Если режим не указан — используется `all` (по умолчанию):

```bash
# Все генерации (по умолчанию)
./07_render.sh borzov

# Только изображения
./07_render.sh borzov --mode image

# Только видео
./07_render.sh borzov --mode video

# Только черновик
./07_render.sh borzov --mode final

# Изображения персонажей (начальный кадр + close look + виды)
./07_render.sh borzov --mode character
```

### Seed

Необязательная опция `--seed N` фиксирует seed генератора картинок/видео
(в режимах `image` и `video`, а также в `all`):

```bash
./07_render.sh borzov --mode image --seed 42
./07_render.sh borzov --mode video --seed 42
```

Без `--seed` используется случайный seed на каждый фрагмент.

---

## Полный flow

```bash
# 0. (Необязательно) Сегментация музыки
./00_music.sh borzov

# 1. Транскрибируем аудио
./01_voice.sh borzov

# 2. План границ сегментов
./02_plan.sh borzov

# 3. Сегментация mp3 (wav-фрагменты для pika)
./03_segwav.sh borzov

# 4. (Необязательно) Персонажи
./04_characters.sh borzov

# 5. Промпты сцен
./05_visualize.sh borzov

# 6. (Необязательно) Review промптов со знанием всего клипа
./06_review.sh borzov

# 7. Генерируем (по умолчанию: image + video + final)
./07_render.sh borzov
```
