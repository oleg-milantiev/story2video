# AGENTS.md — правила разработки Comfy-библиотеки

## 1. Задача

Python-библиотека в папке `comfy/` для детерминированного запуска готовых ComfyUI workflow Qwen Image 2.1 Turbo INT8 и LTX-2.5.

**Не реализовывать:** LLM, генерацию промптов, creative direction, планирование сцен, монтаж, FFmpeg-композицию или FCPXML.

Библиотека читает готовые workflow JSON из `comfy/pipeline/`, подставляет параметры в реальные узлы и отправляет в ComfyUI API. Python-код **не создаёт** workflow graph.

## 2. Структура проекта

```text
project-root/
├── comfy.sh                 # обёртка CLI из корня
├── comfy-run.md             # примеры команд CLI
└── comfy/                   # Python package
    ├── __init__.py          # публичный API
    ├── client.py            # ComfyUI HTTP client
    ├── workflow.py          # Workflow loader + Qwen adapters
    ├── ltx_video.py         # LTX-2.5 video adapters
    ├── pika_h3.py           # Pika H3 Flex ref2va adapter
    ├── exceptions.py        # Типизированные исключения
    ├── main.py              # CLI entry point
    ├── pipeline/            # готовые API-format workflow JSON
    │   ├── image_qwen_image_2_1_turbo_t2i.json
    │   ├── image_qwen_image_2_1_turbo_t2i-no-think.json
    │   ├── image_qwen_image_2_1_turbo_image_edit.json
    │   ├── video_ltx2_5_t2v.json
    │   ├── video_ltx2_5_i2v.json
    │   ├── video_ltx2_5_flf2v.json
    │   └── video_pika_h3_flex_ref2va.json
    ├── example/             # примеры использования библиотеки
    │   ├── comfy.image.py
    │   ├── comfy.image.no.think.py
    │   ├── comfy.upload.py
    │   └── comfy.video.py
    ├── tests/               # unit tests
    │   ├── test_workflow.py
    │   ├── test_client.py
    │   └── test_cli.py
    ├── README.md
    ├── AGENTS.md
    ├── PLAN.md
    └── test-report.md       # отчёт интеграционных тестов
```

Не создавать второй вложенный каталог `comfy/comfy/`. `main.py` находится в `comfy/`. `comfy.sh` и `comfy-run.md` — на уровень выше, в корне проекта.

## 3. Неприкосновенное правило: готовые workflow JSON

Все JSON — готовые ComfyUI API workflows, источник истины.

**Запрещено** создавать, собирать или реконструировать workflow graph программно.

Для каждого запуска:

1. Прочитать JSON из `comfy/pipeline/`.
2. Создать **независимую копию** (`copy.deepcopy`) — исходный JSON не мутируется.
3. Подставить параметры в реальные входы существующих узлов по реальным node ID.
4. Подставить имена файлов, предварительно загруженных в ComfyUI input.
5. Отправить в ComfyUI `/prompt`.
6. Дождаться завершения через `/history/{prompt_id}` polling.
7. Извлечь output metadata из history.
8. Скачать через `/view`.

Перед реализацией изучить фактические JSON, составить карту node ID / class type / input field для каждого изменяемого параметра. Если ожидаемый узел или вход не найден — явная ошибка.

## 4. Обязательные режимы и фактические ограничения

### Qwen Image 2.1 Turbo INT8

| Режим | JSON | Входные данные |
|---|---|---|
| T2I | `image_qwen_image_2_1_turbo_t2i.json` | промпт |
| T2I no-think | `image_qwen_image_2_1_turbo_t2i-no-think.json` | промпт |
| Image edit | `image_qwen_image_2_1_turbo_image_edit.json` | промпт + **1–2** изображения |

**Фактический лимит image edit: 2 изображения.** В workflow JSON ровно два `LoadImage` узла (ID `470`, `508`), подключённые к `TextEncodeQwenImage21` через `images.image_1` / `images.image_2` и к `BatchImagesNode` через `images.image0` / `images.image1`. Adapter валидирует вход и raises `ComfyWorkflowError` при > 2.

### LTX-2.5

| Режим | JSON | Входные данные |
|---|---|---|
| T2V | `video_ltx2_5_t2v.json` | промпт |
| I2V | `video_ltx2_5_i2v.json` | 1 начальное изображение + промпт |
| FLF2V | `video_ltx2_5_flf2v.json` | промпт + **2** fixed-frame изображения |

**Фактический лимит FLF2V: 2 ключевых кадра.** Node `31` → `LTXVAddGuide(frame_idx=0)`, node `39` → `LTXVAddGuide(frame_idx=-1)`. Adapter валидирует дубликаты frame index и unsupported frame indices.

## 5. Конфигурация адреса

- По умолчанию: `COMFY_URL` из окружения.
- CLI: `--comfy-url URL` (приоритет над env).
- Если оба отсутствуют — явная ошибка.
- Не хардкодить адрес тестового сервера.

Тестовый сервер: `http://192.168.2.70:8188`

## 6. API ComfyUI

### ComfyClient

- `POST /prompt` — отправка workflow.
- `GET /history/{prompt_id}` — polling завершения.
- `POST /upload/image` — загрузка изображений в ComfyUI input.
- `GET /view?filename=...` — скачивание output.
- Ожидание с `poll_interval` и `max_wait` timeout.

### Обработка видео

Узел `SaveVideo` кладёт видео в поле `images` с `metadata.kind: "video"`. Клиент автоматически определяет видео по этому метаданным и возвращает `OutputVideoRef`.

### Результат генерации

- `prompt_id`, `status`, `image_refs: list[OutputImageRef]`, `video_refs: list[OutputVideoRef]`.
- `output_type`, `subfolder`, `filename` для каждого ref.
- Скачивание проверяет HTTP status и ненулевой размер файла.

### Upload результат

- `filename`, `subfolder`, `type_` — возвращаются сервером.

## 7. Ориентация

- **По умолчанию:** горизонтальная (16:9).
- **`--portrait` / `portrait=True`:** вертикальная (9:16).
- Поддерживается в Qwen T2I, T2I no-think, LTX T2V, LTX I2V.
- FLF2V использует фиксированные размеры (1376×768), ориентация не настраивается.

Реализовано через подстановку в `ResolutionSelector.aspect_ratio`:
- `16:9 (Widescreen)` — горизонтальная
- `9:16 (Portrait Widescreen)` — вертикальная

## 7.1. Разрешение

- Все пайплайны генерируют кадры/видео примерно **1 мегапиксель**
  (`ResolutionSelector.megapixels: 1` в video-пайплайнах LTX/Pika и Qwen T2I):
  16:9 → 1376×768, 9:16 → 768×1376.
- FLF2V использует фиксированные 1376×768 (`PrimitiveInt` 251:215/251:216),
  ориентация не настраивается.
- Qwen Edit наследует размер первого входного изображения
  (`TextEncodeQwenImage21`, `resolution: 0`); в `--mode edit` первым
  изображением идёт `renderlib/black.png` (1376×768), поэтому кадры
  edit совпадают по размеру с кадрами t2i.

## 8. CLI

`comfy/main.py` — точка входа CLI. Все команды используют те же классы/методы, что и Python API.

`comfy.sh` — обёртка из корня проекта, вычисляет путь относительно себя.

### Поддерживаемые команды

- `image-t2i` — Qwen T2I
- `image-t2i-no-think` — Qwen T2I no-think
- `image-edit` — Qwen edit (1–2 изображения, `--image` повторяемый)
- `video-t2v` — LTX T2V
- `video-i2v` — LTX I2V (1 изображение)
- `video-flf2v` — LTX FLF2V (2 image/frame пары, `--image`/`--frame` повторяемые)
- `upload` — загрузка файла в ComfyUI
- `download` — скачивание output по prompt ID

Для FLF2V: `--image img.png --frame 0 --image end.png --frame -1`.

Примеры команд в `comfy-run.md`.

## 9. Python API

### Импорты

```python
from comfy import ComfyClient
from comfy import QwenT2IAdapter, QwenT2INoThinkAdapter, QwenEditAdapter
from comfy import LTXT2VAdapter, LTXI2VAdapter, LTXFLF2VAdapter
from comfy import WorkflowResult, GenerationResult
from comfy import (
    ComfyError, ComfyConfigError, ComfyWorkflowError,
    ComfyServerError, ComfyTimeoutError, ComfyFileError,
)
```

### Базовое использование

```python
client = ComfyClient()  # COMFY_URL из env
# client = ComfyClient(url="http://...")  # явный URL
# with ComfyClient() as client: ...  # контекстный менеджер
```

### Qwen T2I

```python
adapter = QwenT2IAdapter()
result = adapter.generate(
    prompt="A sunset over mountains",
    client=client,
    output_path="output.png",
    portrait=True,   # vertical 9:16 (default False = 16:9 horizontal)
    seed=42,         # optional
)
```

### Image edit (1–2 изображения)

```python
adapter = QwenEditAdapter()
result = adapter.generate(
    prompt="Make the image blue",
    images=["input/photo.png"],     # 1–2 изображения
    client=client,
    output_path="output.png",
)
```

### LTX Video

```python
adapter = LTXT2VAdapter()
result = adapter.generate(
    prompt="A bird flies",
    client=client,
    duration=5.0,
    fps=25,
    portrait=True,   # optional
    output_path="output.mp4",
)
```

```python
adapter = LTXFLF2VAdapter()
result = adapter.generate(
    prompt="Red to blue transition",
    keyframes=[
        ("input/start.png", 0),
        ("input/end.png", -1),
    ],
    client=client,
    duration=5.0,
    output_path="output.mp4",
)
```

### Pika H3 Flex — Reference-to-Video/Audio

```python
from comfy import PikaH3Ref2VAAdapter

adapter = PikaH3Ref2VAAdapter()
result = adapter.generate(
    prompt="...",
    client=client,
    images=["face.png", "station.png"],  # 0..9 картинок-референсов
    audios=["theme.wav"],                # 0..3 аудио-референсов
    duration=5.0,
    portrait=False,   # optional
    output_path="output.mp4",
)
```

Без `images` и `audios` — режим text-to-video. Референсное видео пока не поддерживается.

## 10. Example scripts

В `comfy/example/`:

- `comfy.image.py` — Qwen T2I
- `comfy.image.no.think.py` — Qwen T2I no-think
- `comfy.upload.py` — загрузка файла
- `comfy.video.py` — LTX I2V

Каждый скрипт импортирует публичный API, не дублирует клиент или workflow patching. argparse/help, ненулевой exit code при ошибке.

## 11. Тестирование

### Unit tests

```bash
python3 -m pytest comfy/tests/ -v
```

### Live-тесты Pika H3 REF2VA

`comfy/tests/test_pika_h3_live.py` — интеграционные прогоны против живого
ComfyUI (сервер недоступен или ассетов нет — тесты пропускаются):

1. text-to-video (без референсов);
2. одна картинка (image & prompt to video);
3. две картинки (сцена + персонаж);
4. картинка + звук (аудио обрезается ffmpeg под длительность клипа).

```bash
COMFY_URL_LIVE=http://192.168.2.70:8188 PIKA_TEST_OUT=/tmp/pika_tests/out \
  python3 -m pytest comfy/tests/test_pika_h3_live.py -v -s
```

Генерация «дешёвая»: 0.3 Мп, ~1 с (39 кадров / 24 fps), фиксированный seed.

Покрывают:
- чтение COMFY_URL, приоритет CLI override
- workflow loading относительно package path
- deep copy независимость JSON
- patching каждого workflow
- ограничение image edit (2 images max)
- ограничение FLF2V (2 keyframes max)
- upload/download
- CLI parsing и exit codes

Файлы тестов:
- `test_workflow.py` — loader/helpers workflow, иерархия исключений
- `test_client.py` — ComfyClient с mock-сессией
- `test_cli.py` — argparse main.py, exit codes, константы адаптеров
- `test_qwen_adapters.py` — Qwen T2I/no-think/edit с фейковым клиентом
  (подстановка промпта/seed/aspect, wiring картинок, зачистка demo-узлов
  470/508, лимиты 1–9)
- `test_ltx_video.py` — LTX T2V/I2V/FLF2V с фейковым клиентом
  (`_duration_to_frames`, wiring, валидация keyframes: дубликаты,
  out-of-range, сортировка, -1)
- `test_pika_h3.py` — PikaH3Ref2VAAdapter с фейковым клиентом
  (0–9 картинок, 0–3 аудио, t2v-режим, зачистка demo-референсов,
  megapixels, коллизии ID)

### Интеграционные тесты на тестовом сервере

`http://192.168.2.70:8188`

Обязательные проверки:
1. Qwen T2I
2. Qwen T2I no-think
3. Qwen edit с 1 изображением
4. Qwen edit с 2 изображениями
5. LTX T2V
6. LTX I2V
7. LTX FLF2V с 2 ключевыми кадрами (frame 0 и frame -1)

### Критерий PASS

- JSON загружен из `comfy/pipeline/`
- Параметры подставлены в фактические поля графа
- ComfyUI принял workflow
- Execution завершилось без ошибки
- Output найден в history
- Output скачан локально
- Локальный файл существует, размер > 0 байт

Отчёт в `comfy/test-report.md`:

| Режим | Статус | Prompt ID | Output | Локальный путь | Размер |
|---|---|---|---|---|---|

Статусы: PASS / FAIL / BLOCKED / UNSUPPORTED.

## 12. Definition of Done

- [x] Публичная Python-библиотека реализована и документирована
- [x] Все 6 режимов вызываются через готовые JSON workflow
- [x] Upload/download реализованы
- [x] `main.py` и `comfy.sh` запускают CLI
- [x] `comfy-run.md` содержит проверенные примеры
- [x] Example scripts используют библиотеку
- [x] Unit tests проходят (52 теста)
- [x] Реальный прогон на `192.168.2.70:8188` выполнен
- [x] Для каждого поддерживаемого режима локальный output > 0 bytes
- [x] `comfy/test-report.md` содержит фактические результаты
