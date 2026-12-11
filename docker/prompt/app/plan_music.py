#!/usr/bin/env python3
"""
Создаёт Markdown-промпт для планирования музыкального клипа из
JSON музыкального анализа (AllInOne: bpm, beats, downbeats,
beat_positions, segments). Промпт строится вокруг структуры
произведения: карта частей трека, сетка долей и тактов, привязка
границ фрагментов к музыкальным событиям.

Транскрипция (voice.md) не включается — её приклеит segmentation.py
к готовому промпту в самом конце (см. раздел ТРАНСКРИПЦИЯ ПЕСНИ).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any


def rounded_list(values: Any, digits: int = 3) -> list[float]:
    if not isinstance(values, list):
        return []
    result = []
    for value in values:
        if isinstance(value, (int, float)) and math.isfinite(value):
            result.append(round(float(value), digits))
    return result


def parse_segments(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Сегменты музыкальной структуры с валидацией таймингов."""
    structure = []
    for item in data.get("segments") or []:
        if not isinstance(item, dict):
            continue
        start = item.get("start")
        end = item.get("end")
        if not isinstance(start, (int, float)) or not isinstance(end, (int, float)):
            continue
        if end <= start:
            continue
        structure.append({
            "label": str(item.get("label", "")).strip() or "part",
            "start": round(float(start), 3),
            "end": round(float(end), 3),
            "duration": round(float(end) - float(start), 3),
        })
    return structure


def compact_music_data(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("Корень music JSON должен быть объектом.")

    structure = parse_segments(data)
    beats = rounded_list(data.get("beats"))
    downbeats = rounded_list(data.get("downbeats"))

    # Downbeats можно вывести из beat_positions, если явных downbeats нет.
    if not downbeats:
        positions = data.get("beat_positions")
        if isinstance(positions, list) and len(positions) == len(beats):
            downbeats = [b for b, p in zip(beats, positions) if p == 1]

    candidates = [s["end"] for s in structure] + beats + downbeats
    if not candidates:
        raise ValueError("В music JSON нет ни segments, ни beats с корректными таймингами.")
    duration = round(max(candidates), 3)

    bpm = data.get("bpm")
    bpm = float(bpm) if isinstance(bpm, (int, float)) and math.isfinite(bpm) else None
    beat_interval = round(60.0 / bpm, 3) if bpm else None
    bar_interval = round(beat_interval * 4, 3) if beat_interval else None

    # Готовая сетка допустимых границ фрагментов: начала тактов и
    # границы частей структуры внутри трека.
    cut_points = sorted(
        {d for d in downbeats if 0 < d < duration}
        | {s["start"] for s in structure if 0 < s["start"] < duration}
    )

    return {
        "duration_seconds": duration,
        "bpm": bpm,
        "beat_interval_seconds": beat_interval,
        "bar_interval_seconds": bar_interval,
        "beat_count": len(beats),
        "first_beat": beats[0] if beats else None,
        "last_beat": beats[-1] if beats else None,
        "beats_seconds": beats,
        "downbeats_seconds": downbeats,
        "cut_points_seconds": [round(c, 3) for c in cut_points],
        "structure": structure,
    }


def format_time_list(values: list[float], limit: int = 0) -> str:
    """Список времён одной строкой через запятую."""
    if not values:
        return "—"
    shown = values if limit <= 0 or len(values) <= limit else values[:limit]
    text = ", ".join(f"{v:.3f}" for v in shown)
    if limit > 0 and len(values) > limit:
        text += f", … (всего {len(values)})"
    return text


def build_structure_map(compact: dict[str, Any]) -> str:
    """Человекочитаемая карта структуры трека: части, длительности, такты."""
    duration = compact["duration_seconds"]
    structure = compact["structure"]
    downbeats = compact["downbeats_seconds"]

    lines = [f"Всего частей: {len(structure)}. Длительность трека: {duration:.3f} с."]
    if structure:
        lines.append("")
        lines.append("| № | Метка части | Начало, с | Конец, с | Длительность, с | Тактов |")
        lines.append("|---|-------------|-----------|----------|-----------------|--------|")
        for i, part in enumerate(structure, start=1):
            bars = sum(
                1 for d in downbeats if part["start"] <= d < part["end"]
            )
            bars_text = str(bars) if bars else "—"
            lines.append(
                f"| {i} | {part['label']} | {part['start']:.3f} "
                f"| {part['end']:.3f} | {part['duration']:.3f} | {bars_text} |"
            )
        if len(structure) > 1:
            labels = [p["label"] for p in structure]
            if len(set(labels)) < len(labels):
                lines.append("")
                lines.append(
                    "Метки частей повторяются — так в музыкальных произведениях "
                    "повторяются куплеты и припевы."
                )
    return "\n".join(lines)


def build_prompt(music_json: Path) -> str:
    data = json.loads(music_json.read_text(encoding="utf-8"))
    compact = compact_music_data(data)

    duration = compact["duration_seconds"]
    structure_map = build_structure_map(compact)

    tempo_text = "темп не определён"
    if compact["bpm"]:
        tempo_text = f"{compact['bpm']:g} BPM"
        if compact["beat_interval_seconds"]:
            tempo_text += f" (доля ≈ {compact['beat_interval_seconds']:.3f} с)"
    if compact["beat_count"]:
        tempo_text += (
            f"; долей: {compact['beat_count']}, "
            f"первая — {compact['first_beat']:.3f} с, "
            f"последняя — {compact['last_beat']:.3f} с"
        )

    downbeat_note = (
        "сетка долей может начинаться позже 0.0 и заканчиваться раньше "
        f"{duration:.3f}: у вступления и аутро ровной доли может не быть"
        if compact["beats_seconds"]
        else "сетка долей в данных отсутствует — опирайся на границы частей"
    )

    bar_text = ""
    if compact["bar_interval_seconds"]:
        bar_text = (
            f"- Длина такта ≈ {compact['bar_interval_seconds']:.3f} с, "
            f"четыре такта ≈ {compact['bar_interval_seconds'] * 4:.3f} с — "
            "ориентир: фрагмент может длиться от одного такта до четырёх.\n"
        )

    # Ожидаемое количество фрагментов: диапазон 2–10 с, средний ~5 с.
    expected = max(1, round(duration / 5.0))
    min_count = max(1, math.ceil(duration / 10.0))
    max_count = max(min_count, math.floor(duration / 3.0))
    cut_points_text = format_time_list(compact["cut_points_seconds"])

    # Разнообразие длительностей: базовый размер — два такта, иногда
    # двойной (четыре такта) и три такта.
    if compact["bar_interval_seconds"]:
        b = compact["bar_interval_seconds"]
        variety_text = (
            "- РАЗНООБРАЗИЕ ДЛИТЕЛЬНОСТЕЙ — минимум 20% сегментов: базовая\n"
            f"  длина сегмента на этом темпе — два такта (≈ {2 * b:.1f} с).\n"
            f"  КАЖДЫЙ ПЯТЫЙ сегмент ОБЯЗАН отличаться от базовой длины:\n"
            f"  короче — один такт (≈ {b:.1f} с) или длиннее — три-четыре\n"
            f"  такта (≈ {3 * b:.1f}–{4 * b:.1f} с). План, где более 80%\n"
            "  сегментов имеют почти одинаковую длительность, будет\n"
            "  отклонён как монотонный."
        )
    else:
        variety_text = (
            "- РАЗНООБРАЗИЕ ДЛИТЕЛЬНОСТЕЙ — минимум 20% сегментов: чередуй\n"
            "  короткие (2–3 с), средние (4–6 с) и длинные (7–10 с)\n"
            "  сегменты. План, где более 80% сегментов имеют почти\n"
            "  одинаковую длительность, будет отклонён как монотонный."
        )

    return f"""# ДАННЫЕ МУЗЫКАЛЬНОГО АНАЛИЗА

Результат анализатора музыкального произведения. Все времена — в секундах.

## Карта структуры трека

{structure_map}

## Ритмическая сетка

- {tempo_text}.
{bar_text}- Доли (сек): {format_time_list(compact['beats_seconds'])}
- начала тактов (downbeats, сек): {format_time_list(compact['downbeats_seconds'])}
- {downbeat_note[0].upper()}{downbeat_note[1:]}.

Метка части (label) — подсказка анализатора, а не гарантированное название
музыкальной части. Ориентируйся прежде всего на тайминги и на то, как части
меняются друг относительно друга.

# ROLE

Ты — специалист по музыкальной структуре и планированию видеоклипов.
Твоя задача на этом этапе — только план границ сегментов будущего
клипа: тайминги начала и окончания, без описаний и промптов.
Результат — один вызов инструмента `plan`.

# ТРАНСКРИПЦИЯ

Транскрипция песни с таймингами приведена в конце этого промпта.
Используй её, чтобы границы сегментов не разрезали слова и
музыкальные фразы; отсутствие текста не означает отсутствие музыки
(инструментальные части).

# ПРАВИЛА СЕГМЕНТАЦИИ

Трек длится {duration:.3f} с. Фрагменты должны быть РАЗНОДЛИНЫМИ и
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

Не выдумывай тайминги. Используй только готовую сетку:

1. Первый фрагмент начинается ровно с 0.0.
2. Последний фрагмент заканчивается ровно на {duration:.3f}.
3. Все остальные границы бери ТОЛЬКО из списка допустимых точек —
   начала тактов (downbeats) и границы частей структуры:
   {cut_points_text}
4. Соседние фрагменты стыкуются без пропусков и наложений: `end`
   предыдущего равен `start` следующего.
5. Больше опирайся на музыкальную структуру из JSON: начала и концы
   частей структуры (start/end каждой строки таблицы выше) — приоритетные
   точки реза, не разрезай части. Внутри частей режь по началам тактов,
   не разрезай музыкальную фразу или важное действие.
6. Часть структуры короче 2 секунд — объедини её с соседней частью
   в один фрагмент.
7. Быстрый ритм и плотная аранжировка — короче фрагменты и динамичнее
   монтаж; спокойные части — ближе к верхней границе диапазона.

Результат — ОДИН вызов инструмента `plan` с массивом `segments`
из объектов {{"start", "end"}} в хронологическом порядке. Текстовые
описания не нужны и не запрашиваются.

# ТРАНСКРИПЦИЯ ПЕСНИ

Далее следует voice.md — транскрипция песни с таймингами.
Используй её, чтобы границы сегментов не разрезали слова
и музыкальные фразы.
"""


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Prepare an LLM prompt for music-to-video scene planning."
    )
    parser.add_argument("music_json", type=Path, help="All-in-one music analysis JSON")
    parser.add_argument(
        "-o", "--output", type=Path, default=Path("music-to-video-prompt.md"),
        help="Output prompt file (default: music-to-video-prompt.md)"
    )
    args = parser.parse_args()

    if not args.music_json.is_file():
        parser.error(f"Файл не найден: {args.music_json}")

    try:
        compact = compact_music_data(
            json.loads(args.music_json.read_text(encoding="utf-8"))
        )
        prompt = build_prompt(args.music_json)
        args.output.write_text(prompt, encoding="utf-8")
    except (ValueError, json.JSONDecodeError, OSError) as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 1

    print(f"Prompt: {args.output}")
    print(f"Duration: {compact['duration_seconds']:.3f} sec")
    print(f"BPM: {compact['bpm']}")
    print(f"Beats: {compact['beat_count']}")
    print(f"Downbeats: {len(compact['downbeats_seconds'])}")
    print(f"Music parts: {len(compact['structure'])}")
    for part in compact["structure"]:
        print(f"  {part['start']:8.3f} – {part['end']:8.3f}  {part['label']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())