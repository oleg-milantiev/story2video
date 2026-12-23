#!/usr/bin/env python3
"""
Визуализация сегментов: итерация по файлам {basename}-NNN-segment.md,
подготовленным plan_music.py или plan_voice.py.

Для каждого segment.md — один запрос к LLM (инструмент `fragment`).
В запрос даётся общее описание из {basename}-000-segment.md (если
файл есть: обзор композиции и озвучки), контекст текущего сегмента
и соседних (предыдущий и следующий, если есть), с акцентом на
текущем. Результат — {basename}-NNN-prompt-image.md и
{basename}-NNN-prompt-video.md. Сегменты, у которых уже есть оба
фрагмента, пропускаются (без перезаписи).

Требует системный промпт, подготовленный
app/prompt/plan_music.py или app/prompt/plan_voice.py
(к нему приклеивается voice.md). Необязательный --style — файл
стилизации: его содержимое добавляется в системный промпт разделом
«# Стилизация ролика» (между voice.md и VISUALIZE_TASK). Необязательный
--segment N — обрабатывается только сегмент с этим номером.
"""

import argparse
import os
import re
import sys
from pathlib import Path

from llm import (
    MAX_VALIDATION_RETRIES,
    make_client,
    parse_time_header,
    parse_voice,
    pick_voice,
    request_tool,
    seconds_to_timestamp,
)

TOOL_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "fragment",
            "description": "Описать один видеосцена.",
            "parameters": {
                "type": "object",
                "properties": {
                    "start": {
                        "type": "number",
                        "description": "Время начала в секундах.",
                    },
                    "end": {
                        "type": "number",
                        "description": "Время окончания в секундах.",
                    },
                    "inote": {
                        "type": "string",
                        "description": (
                            "Краткое, конкретное описание на русском того, "
                            "что должно быть изображено на начальном кадре."
                        ),
                    },
                    "iprompt": {
                        "type": "string",
                        "description": (
                            "Английский промпт для Qwen Image 2.1 Turbo."
                        ),
                    },
                    "vnote": {
                        "type": "string",
                        "description": (
                            "Краткое описание на русском того, что меняется "
                            "и происходит в течение видеофрагмента."
                        ),
                    },
                    "vprompt": {
                        "type": "string",
                        "description": (
                            "Английский промпт для LTX-2.5: движение, "
                            "работа камеры и изменения в сцене."
                        ),
                    },
                    "edit": {
                        "type": "string",
                        "description": (
                            "Английский промпт альтернативной генерации "
                            "стартового кадра для Qwen Image edit: повтор "
                            "промпта iprompt, где персонажи заданы "
                            "фразами вида 'pose and emotion variation of "
                            "<image_N>' без описания их внешности. "
                            "Заполняется всегда."
                        ),
                    },
                    "images": {
                        "type": "array",
                        "description": (
                            "Ссылки на изображения персонажей для поля "
                            "edit: какой образ какого персонажа в каком "
                            "ракурсе используется; пустой массив, если "
                            "персонажей в кадре нет. Заполняется всегда."
                        ),
                        "items": {
                            "type": "object",
                            "properties": {
                                "image": {
                                    "type": "integer",
                                    "description": (
                                        "Номер изображения <image_N> в "
                                        "промпте edit (начинается с 2; "
                                        "<image_1> — чёрная заглушка)."
                                    ),
                                },
                                "person": {
                                    "type": "integer",
                                    "description": (
                                        "Номер персонажа из описаний."
                                    ),
                                },
                                "look": {
                                    "type": "string",
                                    "enum": ["front", "side", "close", "back"],
                                    "description": "Ракурс образа персонажа.",
                                },
                            },
                            "required": ["image", "person", "look"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["start", "end", "inote", "iprompt", "vnote", "vprompt", "edit", "images"],
                "additionalProperties": False,
            },
        },
    }
]

# Инструкции этапа описания сегмента. Приклеиваются к системному промпту
# после voice.md; запросы делаются по одному на каждый *-segment.md.
VISUALIZE_TASK = """# ОПИСАНИЕ СИГМЕНТА

Границы сегментов уже построены и переданы в сегментах — сейчас нужно
описать ОДИН переданный сегмент: текущий. Контекст соседних сегментов
(предыдущий и следующий, если они есть) даёт понимание переходов.

Ты — режиссёр музыкальных видеоклипов и специалист по подготовке сцен
для генеративного пайплайна Qwen Image 2.1 Turbo + LTX-2.5.

## Режиссура

- Строй клип как визуальную драматургию, следующую за структурой музыки.
- Повторяющимся частям песни (повтор куплета или припева) соответствуют
  знакомые мотивы и узнаваемое окружение, но с развитием или изменением
  ситуации.
- Сохраняй идентичность персонажей, одежды, окружения и стиля между
  сценами.
- Инструментальные части раскрывай самостоятельными сценами, переходами
  или развитием атмосферы.
- Используй контекст соседних сегментов из запроса: сцена текущего
  сегмента должна плавно вытекать из предыдущего и подводить к
  следующему, а не повторять их дословно.
- Опирайся на транскрипцию и музыкальные детали сегмента: слова с
  ближайшими таймингами и части структуры задают смысл кадра.
- Добавляй креатив: интересная композиция, выразительный свет и
  цвет, кинематографичные ракурсы, живые детали окружения. Не бойся
  визуальных находок — метафоричные образы, символические предметы,
  неожиданные, но уместные ракурсы и переходы. Креатив должен усиливать
  настроение песни, а не противоречить ему.
- `inote` и `vnote` пиши СТРОГО на русском языке, без вставок на
  других языках (английского и любого иного).
- Если в папке проекта есть описания персонажей (файлы
  {basename}-character-N.md, приложены к системному промпту), опирайся
  на них в описании сцен и ссылайся на их изображения в полях `edit`
  и `images` (см. раздел о персонажах в конце этого задания).

## Поля вызова `fragment`

- `start` (float): время начала в секундах — равно заданному началу
  сегмента;
- `end` (float): время окончания в секундах — равно заданному концу
  сегмента;
- `inote` (text): краткое, конкретное описание на русском того,
  что должно быть изображено на начальном кадре;
- `iprompt` (text): английский промпт для Qwen Image 2.1 Turbo.
  Описывай ОДИН начальный кадр: композицию, персонажей, окружение,
  освещение, стиль, ракурс. Не описывай последовательность действий.
- `vnote` (text): краткое описание на русском того, что меняется
  и происходит в течение видеофрагмента.
- `vprompt` (text): английский промпт для LTX-2.5. Описывай движение
  и изменения в сцене за время фрагмента: действия персонажей, мимику,
  движение камеры (или её отсутствие), изменения освещения и атмосферы.
  Начальная композиция уже задана промптом изображения — фиксируй её
  и описывай именно развитие картинки во времени.
- `edit` (text): английский промпт для Qwen Image edit —
  АЛЬТЕРНАТИВНЫЙ генератор стартового кадра. Заполняется ВСЕГДА.
  По сути это повтор промпта `iprompt`: та же сцена, окружение, свет,
  композиция, но образ каждого персонажа НЕ описывается текстом —
  внешность берётся из заготовленного изображения. Каждый персонаж
  в `edit` задаётся фразой вида «pose and emotion variation of
  <image_N>» плюс его место в кадре, поза и эмоция. НЕ дублируй во
  внешности персонажа (волосы, одежду, приметы) — в промпте `edit`
  их быть не должно. Ссылок на изображения персонажей не добавляй,
  если соответствующего персонажа в кадре нет. Если персонажей в
  кадре нет, `edit` повторяет `iprompt` без ссылок.
- `images` (array): список объектов {image, person, look} — какой образ
  какого персонажа в каком ракурсе используется в промпте `edit`.
  Заполняется ВСЕГДА; пустой массив, если персонажей в кадре нет
  (или в папке нет описаний персонажей).

Промпты самодостаточны: каждый сегмент генерируется отдельно, но
визуальная непрерывность между ними сохраняется.

Не выводи рассуждения и пояснения — только вызов `fragment`: заполнены
должны быть ВСЕ поля, включая `edit` и `images`.

Время округляй до 3 знаков."""

# Знание о полях edit/images добавляется к VISUALIZE_TASK, только если
# в папке проекта есть описания персонажей *-character-N.md.
VISUALIZE_CHARACTERS_TASK = """

## Персонажи и ссылки на изображения

В системном промпте приведены описания персонажей клипа — файлы
{basename}-character-N.md (номер N в заголовке файла — это номер
персонажа). Для каждого персонажа есть заранее сгенерированные
изображения в папке проекта:

- {basename}-character-N.png — полный рост, спереди-сбоку (look front);
- {basename}-character-N-close.png — close look (look close);
- {basename}-character-N-side.png — вид сбоку (look side);
- {basename}-character-N-back.png — вид сзади (look back).

Если в сегменте действуют эти персонажи, ты ОБЯЗАН описать их в
`inote`/`iprompt` СТРОГО по приведённым описаниям: возраст, лицо,
цвет глаз, волосы, одежду, приметы — без самодеятельности и без
изменений цвета и стиля.

Поле `edit` в этом случае заполняется так: повтори `iprompt`, но
НЕ описывай внешность персонажей (волосы, одежду, приметы) — она
уже есть в заготовленных изображениях. Вместо описания каждый
персонаж задаётся в `edit` фразой вида «pose and emotion variation
of <image_N>», после которой уточняются только место в кадре, поза
и эмоция. Пример формулировки: «two teenagers walk away from
camera down the empty street: pose and emotion variation of
<image_2> — mid-stride, cigarette in lips, head slightly turned;
pose and emotion variation of <image_3> — small steps, red
balloon in hand, looking up at the sky». Нумерация изображений
фиксирована: <image_1> — чёрная заглушка (её в промпте не описываем
и на неё не ссылаемся), <image_2> — изображение ПЕРВОГО элемента
массива `images`, <image_3> — второго и так далее. То есть номер
<image_N> в `edit` равен N-1 в массиве `images`: первый элемент
`images` — это <image_2>.

Поле `images` — список объектов {image, person, look}:

- `image` — номер изображения <image_N> в промпте `edit` (начиная
  с 2);
- `person` — номер персонажа из описаний ({basename}-character-N.md);
- `look` — ракурс образа персонажа: one of "front", "side", "close",
  "back".

Пример: {image: 2, person: 1, look: "front"}.

Нумерация <image_N> в `edit` и значения `image` в `images` обязаны
совпадать: элемент `images` с image: 2 — это образ, на который
ссылается <image_2> в промпте edit, image: 3 — <image_3> и т.д.
Если в сегменте нет персонажей из списка — `images` пустой массив,
а `edit` повторяет `iprompt` без ссылок.
"""

SEGMENT_RE = re.compile(
    r"^(?P<basename>.+)-(?P<num>\d{3})-segment\.md$"
)

CHARACTER_FILE_RE = re.compile(
    r"^(?P<basename>.+)-character-(?P<num>\d+)\.md$"
)

# Ракурсы образов персонажей: суффикс файла png -> значение look.
CHARACTER_LOOKS = {
    "": "front",
    "-close": "close",
    "-side": "side",
    "-back": "back",
}


def discover_characters(folder: Path, basename: str) -> list[dict]:
    """Описания персонажей {basename}-character-N.md в папке проекта.

    Возвращает список {"number", "path", "md"} в порядке возрастания
    номера; пустой список, если файлов нет. Для каждого персонажа
    проверяются png-образы четырёх ракурсов (front/close/side/back):
    ключ «looks» — список {"look", "png"} только для существующих
    файлов.
    """
    characters: list[dict] = []
    for path in sorted(folder.glob("*-character-*.md")):
        m = CHARACTER_FILE_RE.match(path.name)
        if not m or m.group("basename") != basename:
            continue
        looks = []
        for suffix, look in CHARACTER_LOOKS.items():
            png = folder / f"{basename}-character-{int(m.group('num'))}{suffix}.png"
            if png.is_file():
                looks.append({"look": look, "png": png})
        characters.append({
            "number": int(m.group("num")),
            "path": path,
            "md": path.read_text(encoding="utf-8").strip(),
            "looks": looks,
        })
    characters.sort(key=lambda c: c["number"])
    return characters


def build_characters_block(characters: list[dict]) -> str:
    """Раздел системного промпта с описаниями персонажей (файлы
    прикладываются целиком, как есть)."""
    parts = [
        "# ПЕРСОНАЖИ КЛИПА",
        "",
        "Описания персонажей ролика (файлы *-character-N.md приложены",
        "целиком). Номер N в заголовке файла — номер персонажа; эти",
        "номера используются в полях images вызова fragment.",
    ]
    for character in characters:
        looks_text = ", ".join(
            f"{item['look']} ({item['png'].name})" for item in character["looks"]
        ) or "png-образы не найдены"
        parts += [
            "",
            f"## Персонаж {character['number']}: {character['path'].name}",
            "",
            f"Доступные png-образы: {looks_text}.",
            "",
            character["md"],
        ]
    return "\n".join(parts) + "\n"


def discover_segments(folder: Path) -> tuple[str, list[tuple[int, Path]], str]:
    """Ищет {basename}-NNN-segment.md в папке; один basename на папку.

    Возвращает basename, список сегментов (без 000) и текст общего
    описания из {basename}-000-segment.md (пустая строка, если файла нет).
    """
    found: dict[str, list[tuple[int, Path]]] = {}
    for path in sorted(folder.glob("*-segment.md")):
        m = SEGMENT_RE.match(path.name)
        if not m:
            continue
        found.setdefault(m.group("basename"), []).append(
            (int(m.group("num")), path)
        )
    if not found:
        raise RuntimeError(
            f"В папке {folder} нет ни одного файла *-segment.md. "
            "Сначала запусти plan_music.py или plan_voice.py."
        )
    if len(found) > 1:
        names = ", ".join(sorted(found))
        raise RuntimeError(
            f"В папке обнаружено несколько basename: {names}. "
            "Используй отдельную папку для каждого ролика."
        )
    basename, segments = next(iter(found.items()))
    segments.sort(key=lambda item: item[0])
    # 000-segment.md — общий обзор, а не сегмент: в список не входит.
    overview_path = folder / f"{basename}-000-segment.md"
    overview_md = ""
    segments = [(num, path) for num, path in segments if num != 0]
    if overview_path.is_file() and segments:
        overview_md = overview_path.read_text(encoding="utf-8").strip()
    elif overview_path.is_file():
        print(f"  предупреждение: 000-segment.md есть, но сегментов нет")
    return basename, segments, overview_md


def write_fragment(
    folder: Path, basename: str, number: int, data: dict, voice: str = ""
):
    start = float(data["start"])
    end = float(data["end"])
    duration = end - start

    time_header = (
        f"[{seconds_to_timestamp(start)} - {seconds_to_timestamp(end)} "
        f"| {duration:.3f} sec]"
    )

    common = (
        f"## Time\n\n"
        f"{time_header}\n\n"
        f"## Voice\n\n{voice.strip()}\n\n"
    )

    image_content = (
        f"# Image fragment\n\n"
        f"{common}"
        f"## Description\n\n{data['inote'].strip()}\n\n"
        f"## Prompt — Qwen Image 2.1 Turbo\n\n{data['iprompt'].strip()}\n"
    )

    # Разделы Edit/Images пишем всегда: edit — обязательное поле
    # (альтернативный генератор стартового кадра), images может быть
    # пустым, если персонажей в кадре нет.
    edit = str(data.get("edit", "")).strip()
    images = data.get("images") or []
    images_text = ", ".join(
        f"{{image: {item['image']}, person: {item['person']}, "
        f"look: {item['look']}}}"
        for item in images
    )
    image_content += (
        f"\n## Edit — Qwen Image Edit\n\n{edit}\n\n"
        f"## Images\n\n{images_text}\n"
    )

    video_content = (
        f"# Video fragment\n\n"
        f"{common}"
        f"## Description\n\n{data['vnote'].strip()}\n\n"
        f"## Prompt — LTX-2.5\n\n{data['vprompt'].strip()}\n"
    )

    image_path = folder / f"{basename}-{number:03d}-prompt-image.md"
    image_path.write_text(image_content, encoding="utf-8")

    video_path = folder / f"{basename}-{number:03d}-prompt-video.md"
    video_path.write_text(video_content, encoding="utf-8")

    print(f"  [{number:03d}] {image_path.name}, {video_path.name} {time_header}")
    return image_path, video_path


def validate_fragment(data: dict) -> None:
    """Проверка полей описания сегмента; ошибки — ValueError для ретрая."""
    for field in ("inote", "iprompt", "vnote", "vprompt", "edit"):
        if not str(data.get(field, "")).strip():
            raise ValueError(f"Пустое поле '{field}'")
    # images — обязательное поле; пустой массив допустим (нет
    # персонажей в кадре), но поле должно присутствовать и быть
    # массивом.
    images = data.get("images")
    if images is None:
        raise ValueError("Нет поля 'images' (пустой массив допустим).")
    if not isinstance(images, list):
        raise ValueError("Поле 'images' должно быть массивом.")
    for i, item in enumerate(images):
        if not isinstance(item, dict):
            raise ValueError(f"images[{i}] не является объектом.")
        for field in ("image", "person", "look"):
            if field not in item:
                raise ValueError(f"images[{i}]: нет поля '{field}'.")
        if not isinstance(item["image"], int) or item["image"] < 2:
            raise ValueError(
                f"images[{i}]: 'image' должно быть целым >= 2 "
                "(<image_1> — чёрная заглушка, персонажи — "
                "с <image_2>)."
            )
        if not isinstance(item["person"], int) or item["person"] < 1:
            raise ValueError(
                f"images[{i}]: 'person' должно быть целым >= 1."
            )
        if item["look"] not in ("front", "side", "close", "back"):
            raise ValueError(
                f"images[{i}]: 'look' должно быть one of "
                "front, side, close, back."
            )


def request_fragment(
    client,
    model: str,
    system_prompt: str,
    number: int,
    total: int,
    start: float,
    end: float,
    current_md: str,
    prev_md: str,
    next_md: str,
    overview_md: str,
) -> dict:
    """Описание одного сегмента: общий обзор + предыдущий и следующий."""
    prev_block = prev_md.strip() if prev_md else (
        "предыдущего сегмента нет — начинается клип."
    )
    next_block = next_md.strip() if next_md else (
        "следующего сегмента нет — клип заканчивается."
    )
    overview_block = overview_md if overview_md else (
        "общего описания нет — опирайся на системный промпт и контекст "
        "сегментов."
    )

    def build_user(error: str = "") -> str:
        retry = (
            f"\n\nПрошлый ответ не прошёл валидацию: {error}. "
            "Исправь ошибку и вызови инструмент fragment заново со всеми "
            "обязательными полями."
            if error else ""
        )
        return (
            f"Сегмент {number} из {total}: {start:.3f} – {end:.3f} "
            f"({end - start:.3f} с).{retry}\n\n"
            f"Общее описание всей работы (композиция и озвучка):\n"
            f"{overview_block}\n\n"
            f"Контекст предыдущего сегмента:\n{prev_block}\n\n"
            f"Контекст следующего сегмента:\n{next_block}\n\n"
            f"Текущий сегмент (акцент описания):\n{current_md.strip()}\n\n"
            "Опиши текущий сегмент: вызови инструмент fragment."
        )

    last_error = ""
    for attempt in range(1, MAX_VALIDATION_RETRIES + 1):
        print(
            f"LLM request (визуализация сегмента {number}/{total}, "
            f"попытка {attempt})..."
        )
        try:
            data = request_tool(
                client, model, system_prompt, build_user(last_error),
                TOOL_SCHEMA,
            )
            validate_fragment(data)
        except ValueError as exc:
            last_error = str(exc)
            print(f"  Ошибка валидации: {last_error}")
            continue
        # Границы сегмента диктует план, а не модель.
        data["start"] = start
        data["end"] = end
        return data
    raise RuntimeError(
        f"Сегмент {number}: {MAX_VALIDATION_RETRIES} попыток, "
        f"последняя ошибка: {last_error}"
    )


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Визуализация сегментов: по каждому *-segment.md — промпты "
            "изображения и видео."
        )
    )
    parser.add_argument(
        "folder", type=Path,
        help="Папка проекта с файлами *-segment.md.",
    )
    parser.add_argument(
        "--prompt", "-p", required=True, type=Path,
        help="Файл системного промпта (.md).",
    )
    parser.add_argument(
        "--style", "-s", type=Path,
        help=(
            "Файл стилизации ролика (.md). Если задан, в системный промпт "
            "добавляется раздел «# Стилизация ролика» (между системным "
            "промптом и заданием визуализации)."
        ),
    )
    parser.add_argument(
        "--voice", type=Path,
        help="Файл озвучки voice.md (по умолчанию {folder}/{basename}-voice.md).",
    )
    parser.add_argument(
        "--segment", type=int, default=None,
        help=(
            "Номер сегмента для описания (необязательно). Если задан, "
            "обрабатывается только сегмент {basename}-NNN-segment.md с этим "
            "номером (NNN — три цифры)."
        ),
    )
    parser.add_argument(
        "--base-url", default=os.getenv("OPENAI_BASE_URL", "http://localhost:8080/v1")
    )
    parser.add_argument(
        "--model", default=os.getenv("OPENAI_MODEL", "qwen3.6-35b-a3b-ud-q4_k_m")
    )
    parser.add_argument("--api-key", default=os.getenv("OPENAI_API_KEY", "EMPTY"))

    args = parser.parse_args()

    folder = args.folder.resolve()
    if not folder.is_dir():
        parser.error(f"Папка не найдена: {folder}")

    prompt_path = args.prompt.resolve()
    if not prompt_path.is_file():
        parser.error(f"Файл не найден: {prompt_path}")

    style_md = ""
    if args.style:
        style_path = args.style.resolve()
        if not style_path.is_file():
            parser.error(f"Файл не найден: {style_path}")
        style_md = style_path.read_text(encoding="utf-8").strip()

    basename, segments, overview_md = discover_segments(folder)

    # --segment: оставляем в списке только выбранный сегмент (контекст
    # соседних и обзор 000 при этом не меняются — запрос получает
    # исходные сегменты). Список до фильтрации нужен для поиска соседей.
    all_segments = segments
    if args.segment is not None:
        segments = [
            (num, path) for num, path in segments
            if num == args.segment
        ]
        if not segments:
            raise RuntimeError(
                f"Сегмент {args.segment:03d} не найден: нет файла "
                f"{basename}-{args.segment:03d}-segment.md в {folder}"
            )

    voice_path = args.voice or folder / f"{basename}-voice.md"
    voice_md = ""
    voice_lines: list[dict] = []
    if voice_path.is_file():
        voice_md = voice_path.read_text(encoding="utf-8").strip()
        if voice_md:
            voice_lines = parse_voice(voice_md)
    else:
        print(f"  предупреждение: voice.md не найден ({voice_path})")

    system_prompt = prompt_path.read_text(encoding="utf-8").strip()
    if voice_md:
        system_prompt = f"{system_prompt}\n\n{voice_md}"
    # Раздел стилизации — между системным промптом (+voice.md) и задачей
    # визуализации; добавляется только если --style задан и файл не пуст.
    if style_md:
        system_prompt = f"{system_prompt}\n\n# Стилизация ролика\n\n{style_md}"
    # Описания персонажей (файлы *-character-N.md целиком) — между
    # стилизацией и задачей визуализации; если файлов нет, раздела нет.
    characters = discover_characters(folder, basename)
    if characters:
        system_prompt = (
            f"{system_prompt}\n\n"
            f"{build_characters_block(characters)}"
        )
    # Для этапа описания к системному промпту добавляется задача
    # визуализации — уже ПОСЛЕ voice.md (и описаний персонажей).
    # Знание о полях edit/images прикладывается только при персонажах.
    visualize_task = VISUALIZE_TASK
    if characters:
        visualize_task += (
            VISUALIZE_CHARACTERS_TASK.replace("{basename}", basename)
        )
    system_prompt = f"{system_prompt}\n\n{visualize_task}"

    client = make_client(args.base_url, args.api_key)

    print(f"Input:  {folder}")
    print(f"Output: {folder}")
    print(f"Model:  {args.model}")
    print(f"Segments: {len(segments)} файлов *-segment.md")
    if characters:
        looks_total = sum(len(c["looks"]) for c in characters)
        print(
            f"Персонажи: {len(characters)} описаний (*-character-N.md), "
            f"png-образов: {looks_total} — добавляются к запросу; "
            "поля edit/images активны"
        )
    else:
        print(
            "Персонажи: *-character-N.md не найдены — запрос без персонажей; "
            "edit повторяет iprompt, images пустой"
        )
    if overview_md:
        print("Обзор: найден {basename}-000-segment.md, добавляется к запросу")
    else:
        print("Обзор: 000-segment.md не найден — запрос без общего описания")

    total = len(all_segments)
    skipped = 0
    for index, (number, segment_path) in enumerate(segments):
        # Позиция сегмента в полном списке — для контекста соседей
        # (при --segment filtered-список короче полного).
        pos = next(i for i, (num, _) in enumerate(all_segments)
                   if num == number)
        # Пропускаем сегменты, у которых уже есть оба MD-фрагмента.
        image_path = folder / f"{basename}-{number:03d}-prompt-image.md"
        video_path = folder / f"{basename}-{number:03d}-prompt-video.md"
        if image_path.is_file() and video_path.is_file():
            print(
                f"\n[{index + 1}/{total}] {segment_path.name} — "
                "пропущен (фрагменты уже существуют)"
            )
            skipped += 1
            continue

        current_md = segment_path.read_text(encoding="utf-8")
        start, end = parse_time_header(current_md)
        prev_md = (
            all_segments[pos - 1][1].read_text(encoding="utf-8")
            if pos > 0 else ""
        )
        next_md = (
            all_segments[pos + 1][1].read_text(encoding="utf-8")
            if pos + 1 < total else ""
        )

        print(
            f"\n[{index + 1}/{total}] {segment_path.name} "
            f"({start:.3f} – {end:.3f} с)"
        )
        data = request_fragment(
            client, args.model, system_prompt, number, total,
            start, end, current_md, prev_md, next_md, overview_md,
        )
        voice = pick_voice(voice_lines, start, end)
        write_fragment(folder, basename, number, data, voice=voice)
        print(f"  inote: {data['inote']}")

    print(
        f"\nГотово! Сохранено фрагментов: {total - skipped}"
        + (f", пропущено: {skipped}" if skipped else "")
    )


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        sys.exit(130)
    except Exception as exc:
        print(f"\nERROR: {exc}", file=sys.stderr)
        sys.exit(1)