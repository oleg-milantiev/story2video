#!/usr/bin/env python3
"""
Двухэтапный планировщик клипа исключительно по транскрипции (voice.md)
— без музыкального анализа. Используется в пайплайне voice2video.

Этап 1: создаёт Markdown-промпт для планирования сегментов будущего
клипа (только план границ, вызов инструмента `plan`).

Этап 2: выполняет запрос к LLM на план границ сегментов (валидация
и ретраи — в llm.py) и создаёт для каждого сегмента файл
{basename}-{num}-segment.md: тайминг сегмента, место сегмента
в озвучке (какие строки затрагивает, в какой части строки
находится и её тайминг).

Полный обзор озвучки (длительность, таблица всех строк) сохраняется
в отдельный файл {basename}-000-segment.md — общий контекст для
этапа визуализации (visualize.py приклеивает его к промпту).

Описание сцен по segment.md выполняет visualize.py.
"""

from __future__ import annotations

import argparse
import math
import os
import sys
from pathlib import Path

from llm import (
    build_voice_table,
    find_gaps,
    format_voice_section,
    get_basename,
    make_client,
    parse_voice,
    request_plan,
    seconds_to_timestamp,
)


def build_prompt(lines: list[dict]) -> str:
    duration = lines[-1]["end"]
    line_table = build_voice_table(lines)
    gaps = find_gaps(lines)

    if gaps:
        gaps_text = "; ".join(f"{g:.3f}–{e:.3f}" for g, e in gaps)
        gaps_note = (
            f"Между строками озвучки есть паузы (промежутки без речи): "
            f"{gaps_text}. Паузы сохраняй: не растягивай сегменты для их "
            "заполнения, не объединяй разные участки озвучки через паузу."
        )
    else:
        gaps_note = "Пауз между строками озвучки нет — речь идёт сплошняком."

    # Ожидаемое количество сегментов: диапазон 3–15 с, средний ~9 с.
    expected = max(1, round(duration / 9.0))
    min_count = max(1, math.ceil(duration / 15.0))
    max_count = max(min_count, math.floor(duration / 3.0))

    variety_text = (
        "- РАЗНООБРАЗИЕ ДЛИТЕЛЬНОСТЕЙ — минимум 20% сегментов: базовая\n"
        "  длина сегмента — средняя (5–8 с). КАЖДЫЙ ПЯТЫЙ сегмент ОБЯЗАН\n"
        "  отличаться от базовой длины: короче (3–5 с) или длиннее (10–15 с).\n"
        "  План, где более 80% сегментов имеют почти одинаковую\n"
        "  длительность, будет отклонён как монотонный."
    )

    return f"""# ДАННЫЕ ТРАНСКРИПЦИИ

Результат транскрипции озвучки. Все времена — в секундах.
Строк озвучки: {len(lines)}. Длительность речи: {duration:.3f} с
(первая строка начинается в {lines[0]['start']:.3f} с).

{gaps_note}

{line_table}

# ROLE

Ты — специалист по монтажу и планированию видеоклипов.
Твоя задача на этом этапе — только план границ сегментов будущего
клипа: тайминги начала и окончания, без описаний и промптов.
Результат — один вызов инструмента `plan`.

# ПРАВИЛА СЕГМЕНТАЦИИ

Озвучка длится {duration:.3f} с. Фрагменты должны быть РАЗНОДЛИНЫМИ и
ДИНАМИЧНЫМИ — это требование важнее плавности.

## Жёсткие ограничения

- МАКСИМУМ: длительность любого фрагмента — не более 15 секунд.
  Фрагмент длиннее 15 секунд недопустим.
- МИНИМУМ: не менее 3 секунд.
- ДИАПАЗОН: варьируй длительности от 3 до 15 секунд.
- ОЖИДАЕМОЕ ЧИСЛО ФРАГМЕНТОВ: порядка {expected} (допустимо {min_count}–{max_count}).
  Если получается заметно меньше — план слишком крупный, разбей его мельче.
{variety_text}

## Границы фрагментов

Не выдумывай тайминги. Опирайся на тайминги строк транскрипции:

1. Первый фрагмент начинается ровно с 0.0.
2. Последний фрагмент заканчивается ровно на {duration:.3f}.
3. Все остальные границы бери на границах строк озвучки: `end` строки
   или `start` следующей строки из таблицы выше.
4. Соседние фрагменты стыкуются без пропусков и наложений: `end`
   предыдущего равен `start` следующего.
5. Границы ставь в естественных местах: между предложениями,
   смысловыми блоками и завершёнными мыслями; не разрезай законченную
   фразу посередине.
6. Строка озвучки длиннее 15 секунд — разлей её на несколько
   логически связанных сегментов по границам предложений внутри неё.
7. Паузы озвучки не перекрывай сегментами и не заполняй их искусственно.

Результат — ОДИН вызов инструмента `plan` с массивом `segments`
из объектов {{"start", "end"}} в хронологическом порядке. Текстовые
описания не нужны и не запрашиваются.

# ТРАНСКРИПЦИЯ ПЕСНИ

Далее следует voice.md — транскрипция с таймингами.
Используй её, чтобы границы сегментов не разрезали слова
и смысловые фразы.
"""


def build_overview_md(voice_lines: list[dict]) -> str:
    """Markdown-файл общего описания {basename}-000-segment.md:
    полный обзор озвучки — общий контекст для визуализации."""
    duration = voice_lines[-1]["end"]
    return (
        "# Обзор озвучки\n\n"
        f"Всего строк озвучки: {len(voice_lines)}. "
        f"Длительность речи: {duration:.3f} с "
        f"(первая строка начинается в {voice_lines[0]['start']:.3f} с).\n\n"
        f"{build_voice_table(voice_lines)}\n"
    )


def build_segment_md(
    voice_lines: list[dict], number: int, total: int, seg: dict
) -> str:
    """Markdown-файл одного сегмента {basename}-{num}-segment.md."""
    start, end = seg["start"], seg["end"]
    time_header = (
        f"[{seconds_to_timestamp(start)} - {seconds_to_timestamp(end)} "
        f"| {end - start:.3f} sec]"
    )
    return (
        f"# Сегмент {number} из {total}\n\n"
        f"## Time\n\n{time_header}\n\n"
        f"## Место сегмента в озвучке\n\n"
        f"{format_voice_section(voice_lines, start, end)}\n"
    )


def run_segmentation(
    prompt: str,
    voice_lines: list[dict],
    voice_md: str,
    folder: Path,
    basename: str,
    base_url: str,
    model: str,
    api_key: str,
) -> list[Path]:
    """Этап 2: план границ сегментов + файлы {basename}-{num}-segment.md."""
    # Контракт проекта: voice.md приклеивается в конец системного промпта
    # (секция ТРАНСКРИПЦИЯ ПЕСНИ должна оставаться последней).
    system_prompt = f"{prompt}\n\n{voice_md}"
    client = make_client(base_url, api_key)
    debug_dir = folder / f"{basename}-llm-requests"

    plan = request_plan(client, model, system_prompt, debug_dir)

    # Файл общего описания: полный обзор озвучки (000-segment.md).
    overview_path = folder / f"{basename}-000-segment.md"
    overview_path.write_text(build_overview_md(voice_lines), encoding="utf-8")
    print(f"  [000/{len(plan)}] {overview_path.name} (общий обзор)")

    paths: list[Path] = []
    for number, seg in enumerate(plan, start=1):
        path = folder / f"{basename}-{number:03d}-segment.md"
        path.write_text(
            build_segment_md(voice_lines, number, len(plan), seg),
            encoding="utf-8",
        )
        paths.append(path)
        print(
            f"  [{number:03d}/{len(plan)}] {path.name} "
            f"({seg['start']:.3f}–{seg['end']:.3f} с)"
        )
    return paths


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "План границ сегментов клипа по транскрипции и файлы segment.md."
        )
    )
    parser.add_argument("voice_md", type=Path, help="Файл транскрипции voice.md")
    parser.add_argument(
        "-o", "--output", type=Path, default=Path("voice-to-video-prompt.md"),
        help="Output prompt file (default: voice-to-video-prompt.md)"
    )
    parser.add_argument(
        "--folder", type=Path,
        help="Папка проекта для segment.md (по умолчанию — родитель -o)",
    )
    parser.add_argument(
        "--prompt-only", action="store_true",
        help="Только сгенерировать промпт, без запросов к LLM",
    )
    parser.add_argument(
        "--base-url", default=os.getenv("OPENAI_BASE_URL", "http://localhost:8080/v1")
    )
    parser.add_argument(
        "--model", default=os.getenv("OPENAI_MODEL", "qwen3.6-35b-a3b-ud-q4_k_m")
    )
    parser.add_argument("--api-key", default=os.getenv("OPENAI_API_KEY", "EMPTY"))
    args = parser.parse_args()

    if not args.voice_md.is_file():
        parser.error(f"Файл не найден: {args.voice_md}")

    try:
        voice_md = args.voice_md.read_text(encoding="utf-8").strip()
        if not voice_md:
            raise ValueError("Файл озвучки пуст.")
        lines = parse_voice(voice_md)
        prompt = build_prompt(lines)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(prompt, encoding="utf-8")
    except (ValueError, OSError) as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 1

    gaps = find_gaps(lines)
    print(f"Prompt: {args.output}")
    print(f"Voice lines: {len(lines)}")
    print(f"Duration: {lines[-1]['end']:.3f} sec")
    print(f"Gaps: {len(gaps)}")
    for g, e in gaps:
        print(f"  пауза {g:.3f} – {e:.3f} ({e - g:.3f} с)")

    if args.prompt_only:
        return 0

    basename = get_basename(args.voice_md)
    folder = args.folder or args.output.parent

    print(f"Model:  {args.model}")
    try:
        paths = run_segmentation(
            prompt, lines, voice_md, folder.resolve(),
            basename, args.base_url, args.model, args.api_key,
        )
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"Ошибка сегментации: {exc}", file=sys.stderr)
        return 1

    print(f"Segments: {len(paths)} файлов *-segment.md в {folder}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())