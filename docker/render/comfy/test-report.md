# Test Report — Comfy Integration Tests

**Дата тестирования:** 2025-12-05
**URL сервера:** http://192.168.2.70:8188
**Клиент:** Python 3.13.5, requests

## Результаты генерации

| Режим | Статус | Prompt ID | Output filename | Локальный путь | Размер, bytes |
|---|---|---|---|---|---|
| Qwen T2I | PASS | 41f76654-60a7-4fdd-bca1-69e8c3d1c143 | Qwen_image_2.1_00211.png | test_output/t2i_result.png | 1432955 |
| Qwen T2I no-think | PASS | f59dfcbd-4ba6-491a-914c-52ea7077d950 | Qwen_image_2.1_00212.png | test_output/t2i_no_think.png | 297950 |
| Qwen Edit (1 image) | PASS | 2ffafd85-784b-480a-82f6-c4d9c2008b83 | Qwen_image_2.1_00213.png | test_output/edit_1img.png | 47402 |
| Qwen Edit (2 images) | PASS | a218d6be-491a-914c-52ea7077d950 | Qwen_image_2.1_00214.png | test_output/edit_2img.png | 23604 |
| Qwen Edit (звезда + небо) | PASS | e688bac6-8e7b-4a6d-8820-8deb3a961ce7 | Qwen_image_2.1_00002_.png | test_output/star_sky_edit.png | 1105814 |
| Qwen Edit (2 img, RU) | PASS | 87f4b228-b390-47b7-be78-4d0ce465c128 | — | test_output/star_sky_edit_2img.png | 2050372 |
| Qwen Edit (2 img, EN) | PASS | 845469b7-8d8d-49fc-844d-56c777f9c8ea | — | test_output/star_sky_edit_en.png | 2025443 |
| Qwen Edit (2 img, `<image_N>`) | PASS | 3291a4e4-16a4-4794-91c1-fff90f77ba36 | — | test_output/star_sky_simple.png | 2055720 |
| Qwen Edit (2 img, improved) | PASS | 7962b5db-bb18-4ca0-82f9-b355d60d36e6 | — | test_output/star_sky_improved.png | 1190232 |
| Qwen Edit (2 img, short) | PASS | d2fa5225-4f0d-94b6-08b394e2b078 | — | test_output/star_sky_v3.png | 1181894 |
| Qwen Edit (4 images, sky + 3 stars) | PASS | 78c97fb2-9825-41e1-a67f-4a7d42af1c55 | — | test_output/stars_in_sky.png | 1260848 |
| LTX T2V | PASS | 1bb8673a-74a1-4af8-b8d6-42293af7bd7a2 | LTX_2.5_t2v_00009_.mp4 | test_output/t2v.mp4 | 1365752 |
| LTX I2V | PASS | 526bcbd7-3034-4c99-9752-ae30ec769ea3 | LTX-2.5_i2v_00001_.mp4 | test_output/i2v.mp4 | 426196 |
| LTX FLF2V | PASS | 4dbefca5-124d-408d-aefd-8ae84099d724 | ltx2.5_flf2v_00001_.mp4 | test_output/flf2v.mp4 | 1192651 |
| LTX FLF2V (эволюция звёзд) | PASS | 68aaf0d7-c15c-4ee1-839e-e8904ab0d5a2 | ltx2.5_flf2v_00002_.mp4 | test_output/flf2v_star_evolution.mp4 | 404536 |
| LTX FLF2V (6→5 лучей) | PASS | — | ltx2.5_flf2v_000xx_.mp4 | test_output/flf2v_6to5.mp4 | 329030 |
| LTX FLF2V (5→4 луча) | PASS | — | ltx2.5_flf2v_000xx_.mp4 | test_output/flf2v_5to4.mp4 | 308942 |

## Upload / Download

| Операция | Статус | Примечание |
|---|---|---|
| Upload image | PASS | test_red.png → test_red.png |
| Upload image | PASS | test_green.png → test_green.png |
| Upload image | PASS | test_blue.png → test_blue.png |
| Download image (output) | PASS | 1432942 bytes |
| Download video (output) | N/A | Не тестировалось отдельно |

### Ориентация

- **По умолчанию:** горизонтальная (16:9).
- **`--portrait` / `portrait=True`:** вертикальная (9:16).
- Поддерживается в Qwen T2I, T2I no-think, LTX T2V, LTX I2V.
- FLF2V использует фиксированные размеры (1280×720), ориентация не настраивается.

### Image Edit

- **Поддерживаемый диапазон:** 1–2 изображения.
- В workflow JSON есть ровно два `LoadImage` узла (ID `470`, `508`), подключённые к `TextEncodeQwenImage21` через `images.image_1` и `images.image_2`, а также к `BatchImagesNode` через `images.image0` и `images.image1`.
- Для поддержки более 2 изображений необходимо расширить workflow JSON.

### FLF2V

- **Поддерживаемый диапазон:** 2 фиксированных кадра.
- Node `31` (LoadImage) подключён к `LTXVAddGuide` с `frame_idx=0` (первый кадр).
- Node `39` (LoadImage) подключён к `LTXVAddGuide` с `frame_idx=-1` (последний кадр).
- Для поддержки произвольных frame indices необходимо добавить дополнительные `LTXVAddGuide` узлы в workflow JSON.

### Видео в ComfyUI

- Видео сохраняются узлом `SaveVideo` в поле `images` (не `videos`) с `metadata.kind: "video"`.
- Библиотека `client._parse_result` автоматически определяет видео по этому метаданным.

## Команды CLI — проверка

| Команда | Статус |
|---|---|
| `image-t2i` | PASS |
| `image-t2i-no-think` | PASS |
| `image-edit` (1 image) | PASS |
| `image-edit` (2 images) | PASS |
| `video-flf2v` | PASS |

## Unit tests

```
51 passed in 4.26s
```

Все unit tests проходят успешно.
