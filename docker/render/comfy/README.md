# Comfy — Python library and CLI for ComfyUI

Библиотека для запуска готовых ComfyUI workflow из Python и командной строки. На текущем этапе поддерживаются workflow Qwen Image 2.1 Turbo INT8 и LTX-2.5.

Библиотека **не генерирует workflow graph**. Она читает готовые API-format JSON из `comfy/pipeline/`, подставляет значения в реальные входы узлов и отправляет изменённый JSON в ComfyUI.

## Назначение

Поддерживаемые сценарии:

| Семейство | Режим | Workflow |
|---|---|---|
| Qwen Image 2.1 Turbo INT8 | Text-to-image | `image_qwen_image_2_1_turbo_t2i.json` |
| Qwen Image 2.1 Turbo INT8 | Text-to-image no-think | `image_qwen_image_2_1_turbo_t2i-no-think.json` |
| Qwen Image 2.1 Turbo INT8 | Image edit, prompt + 1–9 images | `image_qwen_image_2_1_turbo_image_edit.json` |
| LTX-2.5 | Text-to-video | `video_ltx2_5_t2v.json` |
| LTX-2.5 | Image-to-video | `video_ltx2_5_i2v.json` |
| LTX-2.5 | Prompt + 2 fixed-frame images (FLF2V) | `video_ltx2_5_flf2v.json` |
| Pika H3 Flex (MiniMax H3) | Reference-to-video/audio: 0–9 картинок + 0–3 аудио | `video_pika_h3_flex_ref2va.json` |

Фактические ограничения по количеству изображений определяются содержимым workflow JSON.

## Структура

```text
project-root/
├── comfy.sh                 # запуск CLI из корня проекта
├── comfy-run.md             # примеры команд
└── comfy/
    ├── __init__.py          # публичный API
    ├── main.py              # CLI entry point
    ├── client.py            # ComfyUI HTTP client
    ├── workflow.py          # Workflow loader + Qwen adapters
    ├── ltx_video.py         # LTX-2.5 video adapters
    ├── pika_h3.py           # Pika H3 Flex ref2va adapter
    ├── exceptions.py        # Custom exceptions
    ├── pipeline/            # готовые API-format workflow JSON
    ├── example/             # небольшие примеры использования библиотеки
    └── tests/               # unit tests
```

## Установка и зависимости

- Python 3.11+
- `requests` (HTTP client)

```bash
pip install requests
```

## Конфигурация

Библиотека по умолчанию получает URL ComfyUI из переменной окружения:

```bash
export COMFY_URL=http://192.168.2.70:8188
```

CLI дополнительно принимает `--comfy-url`. Явный аргумент CLI имеет приоритет над `COMFY_URL`.

Если URL не задан ни одним способом, приложение завершается с понятной ошибкой.

## Принцип работы с workflow

Для каждого режима библиотека:

1. Загружает соответствующий JSON из `comfy/pipeline/`.
2. Создаёт независимую копию workflow.
3. Подставляет prompt, image inputs, параметры длительности/кадров и другие значения в существующие узлы.
4. Отправляет JSON через ComfyUI `/prompt`.
5. Ожидает завершения через ComfyUI history polling.
6. Получает метаданные выходных файлов.
7. При необходимости скачивает их через `/view`.

Python-код **не создаёт узлы и связи**. Если JSON изменился и ожидаемый input отсутствует, библиотека сообщает об ошибке.

## Публичный Python API

### Создание клиента

```python
from comfy import ComfyClient

# URL из COMFY_URL env var
client = ComfyClient()

# Явный URL
client = ComfyClient(url="http://192.168.2.70:8188")

# Контекстный менеджер
with ComfyClient() as client:
    ...
```

### Qwen Image 2.1 Turbo

```python
from comfy import QwenT2IAdapter, QwenT2INoThinkAdapter, QwenEditAdapter

# Text-to-image (с thinking)
t2i = QwenT2IAdapter()
result = t2i.generate(
    prompt="A sunset over mountains",
    client=client,
    output_path="sunset.png",
    portrait=True,   # вертикальная (9:16), по умолчанию горизонтальная (16:9)
    seed=42,         # опционально (без seed — случайный)
)

# Text-to-image (без thinking)
nt = QwenT2INoThinkAdapter()
result = nt.generate(
    prompt="A minimalist title card",
    client=client,
    output_path="title.png",
)

# Image edit (1–9 изображений, ссылки <image_1>, <image_2>, ...)
edit = QwenEditAdapter()
result = edit.generate(
    prompt="Update <image_1>, replace the star with the star from <image_2>",
    images=["input/photo.png"],
    client=client,
    output_path="edit.png",
)

# Image edit (4 изображения: небо + 3 звезды в ряд)
result = edit.generate(
    prompt="Update <image_1>, place the star from <image_2>, "
           "the star from <image_3>, and the star from <image_4> "
           "in a horizontal row across the sky.",
    images=["input/sky.png", "input/star1.png", "input/star2.png", "input/star3.png"],
    client=client,
    output_path="stars_in_sky.png",
)
```

### LTX-2.5 Video

```python
from comfy import LTXT2VAdapter, LTXI2VAdapter, LTXFLF2VAdapter

# Text-to-video
t2v = LTXT2VAdapter()
result = t2v.generate(
    prompt="A bird flies across the sky",
    client=client,
    duration=5.0,
    fps=25,
    output_path="bird.mp4",
)

# Image-to-video
i2v = LTXI2VAdapter()
result = i2v.generate(
    image="input/start.png",
    prompt="The title flies into frame",
    client=client,
    duration=5.0,
    output_path="i2v.mp4",
)

# Fixed-frame-to-video (2 keyframes)
flf2v = LTXFLF2VAdapter()
result = flf2v.generate(
    prompt="Red to blue transition",
    keyframes=[
        ("input/start.png", 0),
        ("input/end.png", -1),
    ],
    client=client,
    duration=5.0,
    fps=24,
    output_path="transition.mp4",
)

# Pika H3 Flex — reference-to-video/audio (0..9 картинок, 0..3 аудио)
ref2va = PikaH3Ref2VAAdapter()
result = ref2va.generate(
    prompt="...",
    client=client,
    images=["face.png", "station.png"],  # опционально, 0..9
    audios=["theme.wav"],                # опционально, 0..3
    duration=5.0,
    output_path="ref2va.mp4",
)
```

### Upload / Download

```python
# Upload image to ComfyUI input
upload = client.upload_image("input/photo.png")
print(f"Uploaded: {upload.filename}")

# Download image output
from comfy.client import OutputImageRef

img_ref = OutputImageRef(filename="result.png", subfolder="", output_type="output")
dest = client.download_output(img_ref, "download/result.png")
print(f"Saved: {dest} ({dest.stat().st_size} bytes)")
```

### Result types

```python
# WorkflowResult
result.prompt_id          # str
result.workflow_filename  # str
result.local_output_path  # str | None
result.size_bytes         # int | None

# GenerationResult
gen.prompt_id
gen.status
gen.outputs
gen.image_refs  # list[OutputImageRef]
gen.video_refs  # list[OutputVideoRef]
```

### Exceptions

```python
from comfy import (
    ComfyError,           # base
    ComfyConfigError,     # URL not set
    ComfyWorkflowError,   # workflow JSON issue
    ComfyServerError,     # execution error
    ComfyTimeoutError,    # generation timeout
    ComfyFileError,       # upload/download issue
)
```

## CLI

Точка входа CLI находится в `comfy/main.py`. Из корневой папки проекта команды запускаются через `./comfy.sh`.

Полные примеры команд в [`comfy-run.md`](../comfy-run.md).

```bash
# Image T2I
./comfy.sh --comfy-url http://192.168.2.70:8188 \
    image-t2i --prompt "..." --output out.png

# Image edit (single image)
./comfy.sh --comfy-url http://192.168.2.70:8188 \
    image-edit --prompt "Replace the star in <image_1> to the star from <image_2>" \
    --image sky_with_star.png --image reference_star.png --output out.png

# Image edit (multi-image: 4 images)
./comfy.sh --comfy-url http://192.168.2.70:8188 \
    image-edit --prompt "Update <image_1>, place the star from <image_2>, " \
        "the star from <image_3>, and the star from <image_4> " \
        "in a horizontal row across the sky." \
    --image sky.png --image star_of_david.png --image soviet_star.png \
    --image telescope_star.png --output stars_in_sky.png

# Video FLF2V
./comfy.sh --comfy-url http://192.168.2.70:8188 \
    video-flf2v --prompt "..." --image start.png --frame 0 --image end.png --frame -1 --output out.mp4

# Upload / Download
./comfy.sh --comfy-url http://192.168.2.70:8188 upload --file photo.png
./comfy.sh --comfy-url http://192.168.2.70:8188 download --prompt-id <id> --index 0 --output out.png
```

## Файловые операции

Библиотека умеет:

- загружать локальные изображения в ComfyUI input;
- скачивать изображения из ComfyUI output;
- скачивать видео из ComfyUI output (включая видео, хранимые в `images` массиве с `metadata.kind: video`).

Скачивание проверяет HTTP status и наличие локального файла ненулевого размера.

## Тестирование

### Unit tests

```bash
cd project-root
python3 -m pytest comfy/tests/ -v
```

### Интеграционное тестирование

Реальный тестовый сервер:

```
http://192.168.2.70:8188
```

Все 6 режимов запускаются фактическим прогоном на сервере. Для каждого режима PASS означает, что workflow принят ComfyUI, выполнение завершилось, output скачан локально и его размер больше нуля байт.

Отчёт сохраняется в `comfy/test-report.md`.

## Ограничения workflow

| Режим | Макс. входных изображений | Примечание |
|---|---|---|
| Qwen T2I | 0 | Только текст |
| Qwen T2I no-think | 0 | Только текст |
| Qwen Image Edit | 9 | Динамическое добавление LoadImage узлов |
| LTX T2V | 0 | Только текст |
| LTX I2V | 1 | Одно начальное изображение |
| LTX FLF2V | 2 | frame_idx=0 и frame_idx=-1 |

Для расширения количества ключевых кадров в FLF2V необходимо модифицировать соответствующий workflow JSON. Image Edit поддерживает динамическое добавление до 9 изображений.

## Что не входит в текущую версию

- LLM и OpenAI-compatible API;
- автоматическое написание/улучшение промптов;
- генерация концепций и раскадровки;
- creative batch orchestration;
- монтаж, композитинг и FCPXML;
- визуальный или аудиальный анализ результатов;
- самостоятельная генерация ComfyUI workflow graph.
