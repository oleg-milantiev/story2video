#!/usr/bin/env python3
"""
Создаёт Markdown-промпт для планирования сегментов будущего клипа
исключительно по транскрипции (voice.md) — без музыкального анализа.
Используется в пайплайне voice2video.

Промпт описывает ТОЛЬКО этап 1 (план границ сегментов, вызов
инструмента plan); описание сегментов (этап 2) живёт в segmentation.py.
Транскрипция в промпт НЕ включается — её приклеит segmentation.py
к готовому промпту в самом конце (см. раздел ТРАНСКРИПЦИЯ ПЕСНИ).
"""

from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path

LINE_RE = re.compile(
    r"\[(\d{2}):(\d{2}):(\d{2}\.\d{3})\s*-\s*"
    r"(\d{2}):(\d{2}):(\d{2}\.\d{3})\]\s*(.*)"
)


def parse_timestamp(h: str, m: str, s: str) -> float:
    return int(h) * 3600 + int(m) * 60 + float(s)


def parse_voice(voice_md: str) -> list[dict]:
    """Строки транскрипции с таймингами и текстом."""
    lines = []
    for raw in voice_md.splitlines():
        raw = raw.strip()
        m = LINE_RE.match(raw)
        if not m:
            continue
        h1, m1, s1, h2, m2, s2, text = m.groups()
        start = round(parse_timestamp(h1, m1, s1), 3)
        end = round(parse_timestamp(h2, m2, s2), 3)
        if end <= start:
            continue
        lines.append({
            "start": start,
            "end": end,
            "duration": round(end - start, 3),
            "text": text.strip(),
        })
    if not lines:
        raise ValueError("В voice.md нет ни одной строки с таймингами [HH:MM:SS.mmm - HH:MM:SS.mmm].")
    return lines


def build_line_table(lines: list[dict]) -> str:
    """Человекочитаемая таблица строк транскрипции."""
    rows = ["| № | Начало, с | Конец, с | Длительность, с | Текст |",
            "|---|-----------|----------|-----------------|-------|"]
    for i, line in enumerate(lines, start=1):
        text = line["text"].replace("|", "\\|")
        rows.append(
            f"| {i} | {line['start']:.3f} | {line['end']:.3f} "
            f"| {line['duration']:.3f} | {text} |"
        )
    return "\n".join(rows)


def find_gaps(lines: list[dict], min_gap: float = 0.3) -> list[tuple[float, float]]:
    """Паузы между строками озвучки (промежутки без речи)."""
    gaps = []
    for prev, nxt in zip(lines, lines[1:]):
        gap = nxt["start"] - prev["end"]
        if gap >= min_gap:
            gaps.append((prev["end"], nxt["start"]))
    return gaps


def build_prompt(lines: list[dict]) -> str:
    duration = lines[-1]["end"]
    line_table = build_line_table(lines)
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

    # Ожидаемое количество сегментов: диапазон 2–10 с, средний ~5 с.
    expected = max(1, round(duration / 5.0))
    min_count = max(1, math.ceil(duration / 10.0))
    max_count = max(min_count, math.floor(duration / 3.0))

    variety_text = (
        "- РАЗНООБРАЗИЕ ДЛИТЕЛЬНОСТЕЙ — минимум 20% сегментов: базовая\n"
        "  длина сегмента — средняя (4–6 с). КАЖДЫЙ ПЯТЫЙ сегмент ОБЯЗАН\n"
        "  отличаться от базовой длины: короче (2–3 с) или длиннее (7–10 с).\n"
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

- МАКСИМУМ: длительность любого фрагмента — не более 10 секунд.
  Фрагмент длиннее 10 секунд недопустим.
- МИНИМУМ: не менее 2 секунд.
- ДИАПАЗОН: варьируй длительности от 2 до 10 секунд.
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
6. Строка озвучки длиннее 10 секунд — разлей её на несколько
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


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Prepare an LLM prompt for voice-only scene segmentation."
    )
    parser.add_argument("voice_md", type=Path, help="Файл транскрипции voice.md")
    parser.add_argument(
        "-o", "--output", type=Path, default=Path("voice-to-video-prompt.md"),
        help="Output prompt file (default: voice-to-video-prompt.md)"
    )
    args = parser.parse_args()

    if not args.voice_md.is_file():
        parser.error(f"Файл не найден: {args.voice_md}")

    try:
        lines = parse_voice(args.voice_md.read_text(encoding="utf-8"))
        prompt = build_prompt(lines)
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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())