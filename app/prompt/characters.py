#!/usr/bin/env python3
"""
Генератор персонажей клипа.

Анализирует общее описание ролика {basename}-000-segment.md (обзор
композиции и озвучки) и находит персонажей, линия которых проходит
через всё повествование песни: герой(и), животное, транспорт,
символический предмет — кто бы ни был «героем» истории. Персонажей
не больше MAX_CHARACTERS (9).

Для каждого персонажа — отдельный запрос к LLM (инструмент `character`,
схема, валидация и ретраи — в llm.py): визуальные параметры
(лицо, причёска, одежда — для человека; порода, окрас — для животного;
марка, цвет — для транспорта и т.п.) на русском и английском.
Результат — файлы {basename}-character-{N}.md: описание визуальных
параметров, которое используется для консистентности создаваемого ролика.

Работает для music2video и voice2video: достаточно
{basename}-000-segment.md в папке проекта (voice.md в папке
используется дополнительно, если есть). Файл стилизации
{basename}-style.md подхватывается автоматически (если есть и не
пуст — добавляется в системный промпт разделом «# Стилизация
ролика» во всех трёх этапах (список персонажей, описание, image
prompt).
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

from llm import (
    CHARACTER_TOOL_SCHEMA,
    MAX_VALIDATION_RETRIES,
    make_client,
    request_character,
    request_tool,
)

# Максимальное число персонажей в клипе (жёсткое ограничение задачи).
MAX_CHARACTERS = 9

# Ответ на этапе 1: список персонажей без описаний.
CHARACTER_LIST_TOOL_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "character_list",
            "description": (
                "Список персонажей песни, чья линия проходит через всё "
                "повествование. Без описаний — только имена и типы."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "characters": {
                        "type": "array",
                        "description": (
                            "Персонажи в порядке появления в песне, "
                            f"не более {MAX_CHARACTERS}."
                        ),
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {
                                    "type": "string",
                                    "description": (
                                        "Короткое имя персонажа на русском."
                                    ),
                                },
                                "type": {
                                    "type": "string",
                                    "description": (
                                        "Тип: человек, животное, транспорт, "
                                        "предмет, другое."
                                    ),
                                },
                                "role": {
                                    "type": "string",
                                    "description": (
                                        "Роль в повествовании на русском: "
                                        "чем персонаж занят в песне."
                                    ),
                                },
                            },
                            "required": ["name", "type", "role"],
                            "additionalProperties": False,
                        },
                        "maxItems": MAX_CHARACTERS,
                    },
                },
                "required": ["characters"],
                "additionalProperties": False,
            },
        },
    }
]

# Задание этапа 1 — поиск персонажей по общему описанию ролика.
CHARACTER_LIST_TASK = """# ПОИСК ПЕРСОНАЖЕЙ

Ты — сценарист и режиссёр музыкальных клипов. Тебе дано общее описание
ролика: обзор музыкальной композиции и полная расшифровка (озвучка) песни.

Найди ПЕРСОНАЖЕЙ, линия которых проходит через всё повествование песни.
Персонаж — это тот, КТО или ЧТО является героем истории:

- человек, о котором поётся («парень идёт по пустынной улице»);
- два и более персонажей, если история про них («вдвоём»);
- животное (лошадка, собака, кот);
- транспорт (машинка, корабль) — если он проходит через сюжет;
- если «герой» абстрактен (город, время года, чувство) — всё равно
  выдели его как персонажа типа «предмет» или «другое», если он
  является центром повествования.

Правила:

- НЕ БОЛЕЕ {max} персонажей. Ограничивайся теми, чья линия реально
  проходит через песню; массовку, эпизодические образы и однократно
  упомянутых лиц не включай.
- Если в песне нет выраженных персонажей (абстрактная лирика), верни
  один-два центральных образа-персонажа (тип «предмет» или «другое»).
- Имена — короткие и нейтральные: «Парень», «Девушка», «Красный
  грузовик». Не выдумывай клички, которых нет в тексте.
- `role` — чем персонаж занят в песне, его линия в повествовании.
- Все текстовые поля — СТРОГО на русском языке, без вставок на
  английском и любом другом языке.

Результат — ОДИН вызов инструмента `character_list` со списком
персонажей. Описания внешности не нужны — они запрашиваются отдельно.
"""

# Задание этапа 2 — описание одного персонажа.
CHARACTER_TASK = """# ОПИСАНИЕ ПЕРСОНАЖА

Ты — художник-постановщик музыкального клипа. Тебе дано общее описание
ролика (композиция и озвучка песни) и один персонаж из найденного списка.

Опиши ПЕРСОНАЖА так, чтобы его можно было однозначно и КОНСИСТЕНТНО
генерировать на всех сценах клипа. Это описание визуальных параметров —
оно будет использовано как фиксированный облик персонажа.

БЮДЖЕТ ДЕТАЛИЗАЦИИ:

- Описание должно быть ПОДРОБНЫМ — не менее 250 слов. Чем конкретнее
  облик, тем консистентнее все сцены клипа; короткое описание
  означает, что генератор достроит детали сам и персонаж «поплывёт».
- Каждая категория раскрывается конкретикой: точные оттенки цвета
  («тёмно-каштановый», а не «тёмный»), фактура тканей, посадка и
  состояние одежды (потёртости, катышки, засаленность), мелкая
  пластика тела.
- Расплывчатые формулировки («обычная одежда», «среднего телосложения»,
  «привлекательная внешность») ЗАПРЕЩЕНЫ: если детали нет в песне —
  додумай её и зафиксируй как факт.

Требования к описанию по типу персонажа:

- ЧЕЛОВЕК: лицо (форма, черты, кожа — тон, текстура, веснушки/морщины),
  возраст, телосложение, рост, ЦВЕТ ГЛАЗ, цвет и длина волос, причёска,
  руки и ногти, осанка, походка, типичные выражения лица и жесты,
  одежда (верх, низ, обувь, аксессуары — ткань, посадка, износ),
  характерные детали (шрамы, татуировки, приметы).
- ЖИВОТНОЕ: вид и порода, окрас (узоры, пятна, оттенок), размер и вес,
  шерсть (длина, текстура, состояние), цвет глаз, ошейник/аксессуары,
  привычные движения и повадки.
- ТРАНСПОРТ: марка и модель (если уместно), тип кузова, цвет (оттенок
  и состояние ЛКП — царапины, ржавчина, потёртости), состояние,
  номера/надписи, аксессуары, видимый салон.
- ПРЕДМЕТ: форма, цвет, размер, материал, фактура, состояние, износ,
  характерные детали.

Описание должно опираться на контекст песни (эпоха, стиль, сюжет),
но конкретику, которой в песне нет, ты допридумываешь сам — единообразно
и правдоподобно. Выдуманные детали фиксируются в описании как факт:
персонаж во всём клипе должен выглядеть одинаково.

Описание и все поля — СТРОГО на русском языке, без вставок на
английском и любом другом языке.

Поля вызова `character`:

- `name` — короткое имя персонажа (как в списке);
- `type` — тип персонажа;
- `role` — роль в повествовании песни;
- `description` — визуальное описание на русском.

Не выводи рассуждения и пояснения — только вызов инструмента `character`
со всеми четырьмя полями.
"""

# Задание этапа 3 — промпт для Qwen Image text-to-image.
IMAGE_PROMPT_TOOL_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "image_prompt",
            "description": (
                "Английский промпт для Qwen Image text-to-image: "
                "визуализация персонажа."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {
                        "type": "string",
                        "description": (
                            "Подробный промпт на английском для Qwen Image "
                            "text-to-image: полный рост персонажа, нейтральный "
                            "фон, равномерное освещение, вид спереди, "
                            "все визуальные детали облика."
                        ),
                    },
                },
                "required": ["prompt"],
                "additionalProperties": False,
            },
        },
    }
]

IMAGE_PROMPT_TASK = """# ПРОМПТ ДЛЯ ГЕНЕРАЦИИ ИЗОБРАЖЕНИЯ

Ты — художник по концепт-артам. Тебе дано визуальное описание одного
персонажа клипа. Подготовь подробный промпт на английском языке для
генератора изображений Qwen Image (text-to-image), который зафиксирует
этот облик.

Требования к промпту:

- ОДИН персонаж в кадре, БЕЗ текста, надписей и водяных знаков.
- ОБЩИЙ ПЛАН: персонаж виден ЦЕЛИКОМ — от макушки до ног, с запасом
  вокруг фигуры (полный рост, wide/full shot).
- РАКУРС: вид СПЕРЕДИ, немного СБОКУ (three-quarter view, персонаж
  слегка повёрнут к камере), камера на уровне глаз или чуть ниже.
- ФОН: нейтральный, ровный, однотонный (plain neutral background, например
  light gray studio backdrop), без деталей окружения и сюжета песни.
- ОСВЕЩЕНИЕ: равномерное, мягкое, студийное (even, soft, uniform studio
  lighting), без резких теней и контрового света.
- ПОЗА: расслабленная, нейтральная, руки не закрывают лицо и одежду;
  взгляд в камеру или чуть в сторону.
- Сохрани ВСЕ визуальные параметры из описания БЕЗ ПОТЕРЬ: возраст,
  телосложение, рост, черты лица, ЦВЕТ ГЛАЗ, цвет и длину волос,
  причёску, всю одежду (верх, низ, обувь — ткань, посадка, износ),
  аксессуары, приметы (шрамы, веснушки, помаду и т.п.). Не добавляй
  деталей, которых нет в описании, и не меняй цвета.
- Промпт должен быть ПОДРОБНЫМ — не менее 150 слов: каждый параметр
  облика из описания присутствует в промпте отдельной конкретной
  формулировкой (точный оттенок, фактура, состояние).
- Формулировки — в стиле тегов и описаний для image-генерации:
  конкретные прилагательные, без сюжета и действий.

Промпт — ОДИН абзац на английском языке. Не выводи рассуждения — только
вызов инструмента `image_prompt` с полем `prompt`.
"""

SEGMENT_RE = re.compile(
    r"^(?P<basename>.+)-(?P<num>\d{3})-segment\.md$"
)

CHARACTER_RE = re.compile(
    r"^(?P<basename>.+)-character-(?P<num>\d+)\.md$"
)


def discover_basename(folder: Path) -> str:
    """Basename проекта по файлам папки: сначала *-NNN-segment.md,
    затем *-character-N.md; если и их нет — по *-000-segment.md."""
    counts: dict[str, int] = {}
    for path in sorted(folder.glob("*.md")):
        m = SEGMENT_RE.match(path.name)
        if m:
            counts[m.group("basename")] = counts.get(m.group("basename"), 0) + 1
            continue
        m = CHARACTER_RE.match(path.name)
        if m:
            counts[m.group("basename")] = counts.get(m.group("basename"), 0) + 1
    if not counts:
        raise ValueError(
            f"В папке {folder} нет ни одного файла *-segment.md или "
            "*-character-N.md — не могу определить basename проекта."
        )
    if len(counts) > 1:
        names = ", ".join(sorted(counts))
        raise ValueError(
            f"В папке обнаружено несколько basename: {names}. "
            "Используй отдельную папку для каждого ролика."
        )
    return next(iter(counts))


def validate_character_list(args: dict) -> list[dict]:
    """Валидация аргументов инструмента character_list; ошибки — ValueError."""
    characters = args.get("characters")
    if not isinstance(characters, list) or not characters:
        raise ValueError("Список персонажей пуст.")
    result = []
    for item in characters:
        if not isinstance(item, dict):
            raise ValueError("Элемент списка персонажей не является объектом.")
        fields = {}
        for field in ("name", "type", "role"):
            value = str(item.get(field, "")).strip()
            if not value:
                raise ValueError(f"Пустое поле '{field}' в списке персонажей.")
            fields[field] = value
        result.append(fields)
    if len(result) > MAX_CHARACTERS:
        raise ValueError(
            f"Персонажей больше {MAX_CHARACTERS} "
            f"(получено {len(result)})."
        )
    return result


def request_character_list(
    client,
    model: str,
    system_prompt: str,
) -> list[dict]:
    """Список персонажей песни (этап 1), с ретраями при ошибках
    валидации."""
    user = (
        "Найди персонажей песни, чья линия проходит через всё "
        "повествование, и вызови инструмент character_list."
    )
    last_error = ""
    for attempt in range(1, MAX_VALIDATION_RETRIES + 1):
        print(f"LLM request (список персонажей, попытка {attempt})...")
        try:
            args = request_tool(
                client, model, system_prompt, user, CHARACTER_LIST_TOOL_SCHEMA,
            )
            return validate_character_list(args)
        except ValueError as exc:
            last_error = str(exc)
            print(f"  Ошибка валидации: {last_error}")
            if attempt < MAX_VALIDATION_RETRIES:
                user = (
                    f"{user}\n\nПрошлый ответ не прошёл валидацию: "
                    f"{last_error}. Исправь ошибку и вызови инструмент "
                    "character_list заново."
                )
    raise RuntimeError(
        f"Список персонажей: {MAX_VALIDATION_RETRIES} попыток, последняя "
        f"ошибка: {last_error}"
    )


def build_character_md(number: int, total: int, data: dict) -> str:
    """Markdown-файл описания одного персонажа {basename}-character-N.md."""
    return (
        f"# Персонаж {number} из {total}: {data['name']}\n\n"
        f"## Тип\n\n{data['type']}\n\n"
        f"## Роль в повествовании\n\n{data['role']}\n\n"
        f"## Визуальное описание\n\n{data['description']}\n"
    )


def request_image_prompt(
    client,
    model: str,
    system_prompt: str,
    user: str,
) -> str:
    """Промпт для Qwen Image (этап 3): запрос инструмента `image_prompt`
    с ретраями при ошибках валидации. Возвращает текст промпта.
    """
    last_error = ""
    for attempt in range(1, MAX_VALIDATION_RETRIES + 1):
        print(f"LLM request (image prompt, попытка {attempt})...")
        try:
            args = request_tool(
                client, model, system_prompt, user, IMAGE_PROMPT_TOOL_SCHEMA,
            )
            prompt = str(args.get("prompt", "")).strip()
            if not prompt:
                raise ValueError("Пустое поле 'prompt'")
            return prompt
        except ValueError as exc:
            last_error = str(exc)
            print(f"  Ошибка валидации: {last_error}")
            if attempt < MAX_VALIDATION_RETRIES:
                user = (
                    f"{user}\n\nПрошлый ответ не прошёл валидацию: "
                    f"{last_error}. Исправь ошибку и вызови инструмент "
                    "image_prompt заново."
                )
    raise RuntimeError(
        f"Image prompt: {MAX_VALIDATION_RETRIES} попыток, последняя "
        f"ошибка: {last_error}"
    )


def append_image_prompt(path: Path, prompt: str) -> None:
    """Дописывает в файл персонажа раздел «Image Prompt» (или заменяет
    существующий — повторный запуск не плодит дубли)."""
    text = path.read_text(encoding="utf-8").rstrip()
    marker = "\n## Image Prompt"
    if marker in text:
        text = text.split(marker)[0].rstrip()
    path.write_text(f"{text}\n\n## Image Prompt\n\n{prompt}\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Поиск персонажей песни и их визуальных описаний "
            "({basename}-character-N.md) по общему описанию ролика "
            "{basename}-000-segment.md."
        )
    )
    parser.add_argument(
        "folder", type=Path,
        help="Папка проекта с файлом {basename}-000-segment.md.",
    )
    parser.add_argument(
        "--voice", type=Path,
        help="Файл озвучки voice.md (по умолчанию {folder}/{basename}-voice.md, "
        "используется, если есть).",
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

    try:
        basename = discover_basename(folder)
    except ValueError as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 1

    overview_path = folder / f"{basename}-000-segment.md"
    if not overview_path.is_file():
        print(
            f"Ошибка: файл не найден: {overview_path}. "
            "Сначала запусти plan_music.py или plan_voice.py.",
            file=sys.stderr,
        )
        return 1
    overview_md = overview_path.read_text(encoding="utf-8").strip()
    if not overview_md:
        print(f"Ошибка: файл пуст: {overview_path}", file=sys.stderr)
        return 1

    # voice.md в папке — полезный контекст, но не обязателен.
    voice_path = args.voice or folder / f"{basename}-voice.md"
    voice_md = ""
    if voice_path.is_file():
        voice_md = voice_path.read_text(encoding="utf-8").strip()
    else:
        print(f"  предупреждение: voice.md не найден ({voice_path})")

    # Файл стилизации ищется автоматически: {folder}/{basename}-style.md.
    style_md = ""
    style_path = folder / f"{basename}-style.md"
    if style_path.is_file():
        style_md = style_path.read_text(encoding="utf-8").strip()

    system_prompt = f"{overview_md}\n\n{CHARACTER_LIST_TASK.format(max=MAX_CHARACTERS)}"
    if voice_md:
        system_prompt = f"{system_prompt}\n\n{voice_md}"
    # Раздел стилизации — после voice.md; добавляется только если
    # файл стиля есть и не пуст.
    style_section = f"\n\n# Стилизация ролика\n\n{style_md}" if style_md else ""
    if style_section:
        system_prompt += style_section

    client = make_client(args.base_url, args.api_key)

    print(f"Input:   {folder}")
    print(f"Overview: {overview_path.name}")
    print(f"Model:   {args.model}")

    try:
        # Этап 1: список персонажей.
        characters = request_character_list(client, args.model, system_prompt)
        total = len(characters)
        print(f"Персонажей найдено: {total}")

        # Этап 2: описание каждого персонажа — отдельные запросы.
        # Описание опирается на общее описание и голос; описание
        # персонажа добавляется к системному промпту после voice.md.
        # Стилизация (если есть) добавляется так же.
        detail_system = (
            f"{overview_md}\n\n{CHARACTER_TASK}"
            + (f"\n\n{voice_md}" if voice_md else "")
            + style_section
        )
        paths: list[Path] = []
        for number, character in enumerate(characters, start=1):
            user = (
                f"Персонаж {number} из {total}: имя «{character['name']}», "
                f"тип «{character['type']}», роль: {character['role']}. "
                "Опиши его визуальные параметры и вызови инструмент "
                "character."
            )
            data = request_character(
                client, args.model, detail_system, user, CHARACTER_TOOL_SCHEMA,
            )
            path = folder / f"{basename}-character-{number}.md"
            path.write_text(
                build_character_md(number, total, data), encoding="utf-8",
            )
            paths.append(path)
            print(f"  [{number}/{total}] {path.name} — {data['name']} ({data['type']})")

        # Этап 3: промпт для Qwen Image — отдельный запрос на каждый
        # созданный файл *-character-N.md; раздел «Image Prompt»
        # дописывается в файл персонажа.
        for path in paths:
            description_md = path.read_text(encoding="utf-8").strip()
            user = (
                "Вот визуальное описание персонажа клипа:\n\n"
                f"{description_md}\n\n"
                "Подготовь промпт для Qwen Image по требованиям и вызови "
                "инструмент image_prompt."
            )
            prompt = request_image_prompt(
                client, args.model, IMAGE_PROMPT_TASK + style_section, user,
            )
            append_image_prompt(path, prompt)
            print(f"  [{path.name}] раздел Image Prompt добавлен")
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"Ошибка генерации персонажей: {exc}", file=sys.stderr)
        return 1

    print(f"\nГотово! Сохранено описаний: {len(paths)} в {folder}")
    return 0


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        sys.exit(130)
    except Exception as exc:
        print(f"\nERROR: {exc}", file=sys.stderr)
        sys.exit(1)