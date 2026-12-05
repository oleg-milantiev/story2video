# comfy-run.md — примеры команд Comfy CLI

## Настройка

Установите переменную окружения `COMFY_URL` или передавайте `--comfy-url` в каждой команде.

```bash
export COMFY_URL=http://192.168.2.70:8188
```

## Запуск из корня проекта

```bash
./comfy.sh <команда> [опции]
# или
python3 comfy/main.py <команда> [опции]
# или
python3 -m comfy.main <команда> [опции]
```

## image-t2i — Qwen Image 2.1 Turbo Text-to-Image

```bash
./comfy.sh --comfy-url http://192.168.2.70:8188 \
    image-t2i \
    --prompt "A photorealistic desktop computer with glowing data streams" \
    --output output/t2i.png \
    --seed 42
```

### Вертикальная (портретная) ориентация

```bash
./comfy.sh --comfy-url http://192.168.2.70:8188 \
    image-t2i \
    --prompt "A photorealistic desktop computer with glowing data streams" \
    --output output/t2i.png \
    --portrait \
```

## image-t2i-no-think — Qwen Image 2.1 Turbo (без thinking)

```bash
./comfy.sh --comfy-url http://192.168.2.70:8188 \
    image-t2i-no-think \
    --prompt "A minimalist cyan title card on a black background" \
    --output output/t2i_no_think.png
```

## image-edit — Qwen Image 2.1 Turbo Image Editing

Принимает 1–9 входных изображений. В промпте ссылки: `<image_1>`, `<image_2>`, `<image_3>`, …

**Рекомендуемый формат промпта:**
```
Update <image_1>, replace the star with the star from <image_2>
```

Первое изображение — canvas (фон, композиция). Последующие — reference (элементы для переноса).

```bash
# Одно изображение (замена объекта на референс)
./comfy.sh --comfy-url http://192.168.2.70:8188 \
    image-edit \
    --prompt "Replace the star in <image_1> with the star from <image_2>" \
    --image sky_with_star.png \
    --image reference_star.png \
    --output output/edit.png

# Два изображения
./comfy.sh --comfy-url http://192.168.2.70:8188 \
    image-edit \
    --prompt "Update <image_1>, replace the star with the star from <image_2>" \
    --image input/photo1.png \
    --image input/photo2.png \
    --output output/edit_combined.png

# Четыре изображения: небо + 3 звезды в ряд
./comfy.sh --comfy-url http://192.168.2.70:8188 \
    image-edit \
    --prompt "Update <image_1>, place the star from <image_2>, " \
        "the star from <image_3>, and the star from <image_4> " \
        "in a horizontal row across the sky." \
    --image sky.png \
    --image star_of_david.png \
    --image soviet_star.png \
    --image telescope_star.png \
    --output stars_in_sky.png
```

## video-t2v — LTX-2.5 Text-to-Video

```bash
./comfy.sh --comfy-url http://192.168.2.70:8188 \
    video-t2v \
    --prompt "A bird flies across the sky" \
    --output output/t2v.mp4 \
    --duration 5.0 \
    --fps 25 \
    --seed 42
```

## video-i2v — LTX-2.5 Image-to-Video

```bash
./comfy.sh --comfy-url http://192.168.2.70:8188 \
    video-i2v \
    --image input/start.png \
    --prompt "The title flies into frame with a sharp motion" \
    --output output/i2v.mp4 \
    --duration 5.0 \
    --fps 25
```

## video-flf2v — LTX-2.5 Fixed-Frame-to-Video

Принимает пары `--image/--frame`. В workflow JSON зашиты ровно 2 фиксированных кадра:
- `frame=0` — первый кадр (start)
- `frame=-1` — последний кадр (end)

```bash
./comfy.sh --comfy-url http://192.168.2.70:8188 \
    video-flf2v \
    --prompt "A red hand transitions to a blue hand" \
    --image input/start.png --frame 0 \
    --image input/end.png --frame -1 \
    --output output/flf2v.mp4 \
    --duration 5.0 \
    --fps 24
```

## upload — загрузка файла в ComfyUI

```bash
./comfy.sh --comfy-url http://192.168.2.70:8188 \
    upload \
    --file input/photo.png \
    --file input/another.png
```

## download — скачивание результата по prompt ID

```bash
# Скачать первый output из истории
./comfy.sh --comfy-url http://192.168.2.70:8188 \
    download \
    --prompt-id <prompt_id_из_прошлого_запуска> \
    --index 0 \
    --output output/result.png
```

## Python API примеры

### Пример 1: Генерация изображения

```python
from comfy import ComfyClient, QwenT2IAdapter

client = ComfyClient()  # COMFY_URL из окружения
adapter = QwenT2IAdapter()

result = adapter.generate(
    prompt="A sunset over mountains",
    client=client,
    output_path="output/sunset.png",
)
print(f"Saved: {result.local_output_path} ({result.size_bytes} bytes)")
client.close()
```

### Пример 2: Image edit

```python
from comfy import ComfyClient, QwenEditAdapter

client = ComfyClient()
adapter = QwenEditAdapter()

result = adapter.generate(
    prompt="Make the image blue",
    images=["input/red.png"],
    client=client,
    output_path="output/blue.png",
)
print(f"Saved: {result.local_output_path}")
client.close()
```

### Пример 3: Video FLF2V

```python
from comfy import ComfyClient, LTXFLF2VAdapter

client = ComfyClient()
adapter = LTXFLF2VAdapter()

result = adapter.generate(
    prompt="Red to blue transition",
    keyframes=[
        ("input/start.png", 0),
        ("input/end.png", -1),
    ],
    client=client,
    duration=5.0,
    fps=24,
    output_path="output/transition.mp4",
)
print(f"Saved: {result.local_output_path}")
client.close()
```

## Ограничения workflow

| Режим | Макс. входных изображений | Примечание |
|---|---|---|
| Qwen T2I | 0 | Только текст |
| Qwen T2I no-think | 0 | Только текст |
| Qwen Image Edit | 2 | Ограничение workflow JSON |
| LTX T2V | 0 | Только текст |
| LTX I2V | 1 | Одно начальное изображение |
| LTX FLF2V | 2 | frame_idx=0 и frame_idx=-1 |

Для расширения количества изображений в edit или FLF2V необходимо модифицировать соответствующий workflow JSON.
