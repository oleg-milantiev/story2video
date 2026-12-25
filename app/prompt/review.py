#!/usr/bin/env python3
"""
Review-режим промптов сегментов: переработка всех
{basename}-NNN-prompt-image.md / {basename}-NNN-prompt-video.md
со знанием всего клипа.

Цикл по сегментам: для каждого сегмента системный промпт содержит
ТЕКУЩЕЕ состояние всех файлов проекта (базовый промпт, voice.md,
стилизация, описания персонажей, обзор 000, все *-segment.md, все
*-prompt-image.md / *-prompt-video.md). Вызов — тот же инструмент
fragment, что и при создании (новых полей нет). После каждой удачной
правки файлы сегмента записываются на диск, а следующая итерация
пересобирает системный промпт из обновлённых файлов.

Строго один проход: если понадобится второй — перезапустите скрипт.
Сегмент на ревью помечен в состоянии проекта. Если сцена полностью
консистентна, модель возвращает текущие тексты без изменений
(идемпотентность); файл перезаписывается только при реальных правках.

Перед запуском все *-prompt-image.md / *-prompt-video.md проекта
копируются в папку {folder}/review-{NN} (следующий свободный номер)
— бэкап состояния до правок; git не используется.

Требует системный промпт, подготовленный plan_music.py / plan_voice.py,
и уже созданные фрагменты (visualize.py). Файл стиля
{basename}-style.md подхватывается автоматически.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
from pathlib import Path

from llm import (
    MAX_VALIDATION_RETRIES,
    make_client,
    parse_time_header,
    parse_voice,
    pick_voice,
    request_tool,
)
from visualize import (
    TOOL_SCHEMA,
    build_characters_block,
    discover_characters,
    discover_segments,
    validate_fragment,
    write_fragment,
)

# Задание review-прохода. Прикладывается к системному промпту после
# описаний персонажей; состояние проекта — уже ПОСЛЕ задания.
REVIEW_TASK = """# REVIEW И ПРАВКА СИГМЕНТА

Ты — режиссёр музыкальных видеоклипов. Тебе дано ПОЛНОЕ текущее
состояние проекта: обзор композиции и озвучки, стилизация, описания
персонажей, план границ всех сегментов и уже готовые описания всех
сегментов (кадры и видео). Состояние актуально: правки предыдущих
сегментов уже учтены.

Сейчас на ревью ОДИН сегмент — он помечен в состоянии проекта.
Проверь его сцену по всему клипу и при необходимости исправь её,
вызвав инструмент fragment (тот же, что и при создании).

## Что проверять

- Консистентность персонажей: облик, одежда, приметы — строго по
  описаниям персонажей; персонаж во всех сегментах выглядит одинаково.
- Пространство и свет: окружение не противоречит другим сегментам;
  время суток и освещение логично развиваются по ходу песни.
- Последовательность: сцена вытекает из предыдущего сегмента и
  подводит к следующему; без дословных повторов композиций.
- Камера: статичный кадр предпочтителен (большинство сцен), движение
  камеры допустимо, но не приветствуется — редко и только там, где
  оно драматургически оправданно; проверь баланс и у текущего
  сегмента.
- Языковой контракт: inote/vnote — СТРОГО на русском; iprompt,
  vprompt, edit — на английском. Никаких артефактов и смешения
  языков в полях.
- Поля edit/images: edit — повтор iprompt, где персонажи заданы
  фразами вида «pose and emotion variation of <image_N>» без описания
  внешности; images соответствует edit.

## Как править

- ПРИНЦИП МИНИМАЛЬНОЙ ПРАВКИ: исправь только противоречия и ошибки;
  всё, что верно — верни дословно как есть.
- Если сцена полностью консистентна — верни текущие тексты без
  изменений (вызови fragment с текущими значениями полей).
- start/end не изменяй — границы диктует план сегмента.
- Сохраняй индивидуальность сцены: не переписывай верную сцену «под
  средний стиль» остального клипа.

Не выводи рассуждения и пояснения — только вызов fragment со всеми
полями. Время округляй до 3 знаков."""

# Заголовки секций MD-фрагментов (пишутся write_fragment из visualize.py).
IMAGE_DESC_TITLE = "Description"
IMAGE_PROMPT_TITLE = "Prompt — Qwen Image 2.1 Turbo"
EDIT_TITLE = "Edit — Qwen Image Edit"
IMAGES_TITLE = "Images"
VIDEO_PROMPT_TITLE = "Prompt — LTX-2.5"

IMAGE_ITEM_RE = re.compile(
    r"\{image:\s*(?P<image>\d+),\s*person:\s*(?P<person>\d+),"
    r"\s*look:\s*(?P<look>\w+)\}"
)


def make_backup(folder: Path) -> Path:
    """Копирует все *-prompt-image.md / *-prompt-video.md проекта в
    папку review-{NN} (следующий свободный номер) — бэкап состояния
    до правок. Возвращает путь к папке бэкапа."""
    n = 1
    while (folder / f"review-{n:02d}").exists():
        n += 1
    backup_dir = folder / f"review-{n:02d}"
    backup_dir.mkdir()
    count = 0
    for pattern in ("*-prompt-image.md", "*-prompt-video.md"):
        for path in sorted(folder.glob(pattern)):
            shutil.copy2(path, backup_dir / path.name)
            count += 1
    print(f"Бэкап до правок: {backup_dir.name}/ ({count} файлов)")
    return backup_dir


def read_section(text: str, title: str) -> str:
    """Секцию «## {title}» из MD-текста; пустая строка, если секции нет."""
    pattern = rf"##\s*{re.escape(title)}\s*\n(.*?)(?=\n## |\Z)"
    match = re.search(pattern, text, re.S)
    return match.group(1).strip() if match else ""


def parse_images(text: str) -> list[dict]:
    """Секцию «Images» в список объектов {image, person, look}."""
    return [
        {
            "image": int(m.group("image")),
            "person": int(m.group("person")),
            "look": m.group("look"),
        }
        for m in IMAGE_ITEM_RE.finditer(text)
    ]


def read_fragment(folder: Path, basename: str, number: int) -> dict | None:
    """Текущее состояние фрагментов сегмента; None, если хотя бы одного
    файла нет (сегмент не может быть отревьюен)."""
    image_path = folder / f"{basename}-{number:03d}-prompt-image.md"
    video_path = folder / f"{basename}-{number:03d}-prompt-video.md"
    if not image_path.is_file() or not video_path.is_file():
        return None
    image_md = image_path.read_text(encoding="utf-8")
    video_md = video_path.read_text(encoding="utf-8")
    return {
        "inote": read_section(image_md, IMAGE_DESC_TITLE),
        "iprompt": read_section(image_md, IMAGE_PROMPT_TITLE),
        "edit": read_section(image_md, EDIT_TITLE),
        "images": parse_images(read_section(image_md, IMAGES_TITLE)),
        "vnote": read_section(video_md, IMAGE_DESC_TITLE),
        "vprompt": read_section(video_md, VIDEO_PROMPT_TITLE),
    }


def build_project_state(
    folder: Path, basename: str, segments: list[tuple[int, Path]],
    review_number: int, overview_md: str,
) -> str:
    """Раздел системного промпта с полным текущим состоянием проекта:
    обзор 000 и все файлы сегментов (план, кадр, видео) целиком.
    Файлы ревьюемого сегмента помечены."""
    parts = [
        "# ТЕКУЩЕЕ СОСТОЯНИЕ ПРОЕКТА",
        "",
        "Все файлы клипа приложены целиком: обзор композиции и озвучки,",
        "план границ (*-segment.md), описания кадров (*-prompt-image.md)",
        "и видео (*-prompt-video.md). Состояние актуально: правки",
        "предыдущих сегментов уже учтены. Файлы сегмента на ревью",
        "помечены.",
    ]
    if overview_md:
        parts += [
            "",
            f"## Файл {basename}-000-segment.md",
            "",
            overview_md,
        ]
    for number, segment_path in segments:
        files = [
            segment_path,
            folder / f"{basename}-{number:03d}-prompt-image.md",
            folder / f"{basename}-{number:03d}-prompt-video.md",
        ]
        for path in files:
            if not path.is_file():
                continue
            note = ""
            if number == review_number and path.name.endswith(
                    ("-prompt-image.md", "-prompt-video.md")):
                note = " (НА РЕВЬЮ — исправлять этот сегмент)"
            parts += [
                "",
                f"## Файл {path.name}{note}",
                "",
                path.read_text(encoding="utf-8").strip(),
            ]
    return "\n".join(parts) + "\n"


def diff_fragment(current: dict, data: dict) -> list[str]:
    """Какие поля фрагмента отличаются от текущего состояния файла."""
    changed = []
    for field in ("inote", "iprompt", "vnote", "vprompt", "edit"):
        if str(data.get(field, "")).strip() != current.get(field, ""):
            changed.append(field)
    returned_images = [
        {"image": it["image"], "person": it["person"], "look": it["look"]}
        for it in (data.get("images") or [])
    ]
    if returned_images != current.get("images", []):
        changed.append("images")
    return changed


def request_review(
    client,
    model: str,
    system_prompt: str,
    number: int,
    total: int,
    start: float,
    end: float,
) -> dict:
    """Ревью одного сегмента: вызов инструмента fragment с ретраями при
    ошибках валидации. Границы сегмента диктует план, а не модель."""
    user = (
        f"Ревью сегмента {number} из {total}: {start:.3f} – {end:.3f} "
        f"({end - start:.3f} с).\n\n"
        "Сегмент на ревью помечен в состоянии проекта. Проверь его сцену "
        "по всему клипу и вызови инструмент fragment: исправь только "
        "противоречия и ошибки; при полной консистентности верни текущие "
        "тексты без изменений."
    )
    last_error = ""
    for attempt in range(1, MAX_VALIDATION_RETRIES + 1):
        print(
            f"LLM request (ревью сегмента {number}/{total}, "
            f"попытка {attempt})..."
        )
        try:
            data = request_tool(
                client, model, system_prompt, user, TOOL_SCHEMA,
            )
            validate_fragment(data)
        except ValueError as exc:
            last_error = str(exc)
            print(f"  Ошибка валидации: {last_error}")
            if attempt < MAX_VALIDATION_RETRIES:
                user = (
                    f"{user}\n\nПрошлый ответ не прошёл валидацию: "
                    f"{last_error}. Исправь ошибку и вызови инструмент "
                    "fragment заново со всеми обязательными полями."
                )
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
            "Review промптов сегментов: переработка всех "
            "*-NNN-prompt-image.md / *-NNN-prompt-video.md со знанием "
            "всего клипа (один проход, промпт пересобирается после "
            "каждой правки)."
        )
    )
    parser.add_argument(
        "folder", type=Path,
        help="Папка проекта с файлами *-segment.md и *-prompt-*.md.",
    )
    parser.add_argument(
        "--prompt", "-p", required=True, type=Path,
        help="Файл системного промпта (.md).",
    )
    parser.add_argument(
        "--voice", type=Path,
        help="Файл озвучки voice.md (по умолчанию {folder}/{basename}-voice.md).",
    )
    parser.add_argument(
        "--segment", type=int, default=None,
        help=(
            "Номер сегмента для ревью (необязательно). Если задан, "
            "ревьюится только сегмент {basename}-NNN-segment.md с этим "
            "номером; состояние проекта при этом остаётся полным."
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

    basename, all_segments, overview_md = discover_segments(folder)

    # --segment: ревьюится только выбранный сегмент, но состояние
    # проекта в промпте остаётся полным (все сегменты).
    segments = all_segments
    if args.segment is not None:
        segments = [
            (num, path) for num, path in all_segments
            if num == args.segment
        ]
        if not segments:
            raise RuntimeError(
                f"Сегмент {args.segment:03d} не найден: нет файла "
                f"{basename}-{args.segment:03d}-segment.md в {folder}"
            )

    # Файл стилизации ищется автоматически: {folder}/{basename}-style.md.
    style_md = ""
    style_path = folder / f"{basename}-style.md"
    if style_path.is_file():
        style_md = style_path.read_text(encoding="utf-8").strip()

    voice_path = args.voice or folder / f"{basename}-voice.md"
    voice_md = ""
    voice_lines: list[dict] = []
    if voice_path.is_file():
        voice_md = voice_path.read_text(encoding="utf-8").strip()
        if voice_md:
            voice_lines = parse_voice(voice_md)
    else:
        print(f"  предупреждение: voice.md не найден ({voice_path})")

    base_prompt = prompt_path.read_text(encoding="utf-8").strip()

    characters = discover_characters(folder, basename)

    # Бэкап текущего состояния промптов — до первой же правки.
    make_backup(folder)

    client = make_client(args.base_url, args.api_key)

    print(f"Input:  {folder}")
    print(f"Output: {folder}")
    print(f"Model:  {args.model}")
    print(f"Segments: {len(segments)} на ревью (всего в проекте: {len(all_segments)})")
    if characters:
        print(f"Персонажи: {len(characters)} описаний (*-character-N.md)")
    else:
        print("Персонажи: *-character-N.md не найдены — ревью без персонажей")

    total = len(segments)
    edited = 0
    unchanged = 0
    skipped = 0
    for index, (number, segment_path) in enumerate(segments):
        current = read_fragment(folder, basename, number)
        if current is None:
            print(
                f"\n[{index + 1}/{total}] {segment_path.name} — пропущен: "
                "нет *-prompt-image.md или *-prompt-video.md "
                "(сначала visualize.py)"
            )
            skipped += 1
            continue

        start, end = parse_time_header(segment_path.read_text(encoding="utf-8"))
        print(f"\n[{index + 1}/{total}] {segment_path.name} ({start:.3f} – {end:.3f} с)")

        # Системный промпт пересобирается из файлов на диске КАЖДУЮ
        # итерацию — состояние после всех предыдущих правок.
        system_prompt = base_prompt
        if voice_md:
            system_prompt = f"{system_prompt}\n\n{voice_md}"
        if style_md:
            system_prompt = f"{system_prompt}\n\n# Стилизация ролика\n\n{style_md}"
        if characters:
            system_prompt = (
                f"{system_prompt}\n\n{build_characters_block(characters)}"
            )
        system_prompt = (
            f"{system_prompt}\n\n{REVIEW_TASK}\n\n"
            + build_project_state(
                folder, basename, all_segments, number, overview_md,
            )
        )

        data = request_review(
            client, args.model, system_prompt, number, total, start, end,
        )
        changed = diff_fragment(current, data)
        if not changed:
            print("  без изменений — сцена консистентна")
            unchanged += 1
            continue

        voice = pick_voice(voice_lines, start, end)
        write_fragment(folder, basename, number, data, voice=voice)
        edited += 1
        print(f"  изменено: {', '.join(changed)}")
        print(f"  inote: {data['inote']}")

    print(
        f"\nГотово! Отревьюено: {total - skipped}, правок: {edited}, "
        f"без изменений: {unchanged}"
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
