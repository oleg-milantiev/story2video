#!/usr/bin/env python3
"""
Двухэтапный планировщик музыкального клипа.

Этап 1: создаёт Markdown-промпт для планирования клипа из JSON
музыкального анализа (AllInOne: bpm, beats, downbeats,
beat_positions, segments). Промпт строится вокруг структуры
произведения: карта частей трека, сетка долей и тактов, привязка
границ фрагментов к музыкальным событиям.

Этап 2: выполняет запрос к LLM на план границ сегментов (инструмент
`plan`, валидация и ретраи — в llm.py) и создаёт для каждого сегмента
файл {basename}-{num}-segment.md: место сегмента в музыкальной
композиции и в озвучке (тайминг фразы, позиция сегмента в фразе
или её отсутствие), музыкальные детали сегмента (доли, такты,
части структуры).

Полный обзор (темп, все части структуры, таблица всей озвучки)
сохраняется в отдельный файл {basename}-000-segment.md — общий
контекст для этапа визуализации (visualize.py приклеивает его
к промпту каждого сегмента).

Описание сцен по segment.md выполняет visualize.py.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

from llm import (
    build_voice_table,
    format_voice_section,
    make_client,
    parse_voice,
    request_plan,
    seconds_to_timestamp,
)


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


def structure_overview_lines(compact: dict[str, Any]) -> list[str]:
    """Компактный обзор всех частей трека: одна строка на часть.

    Используется в карте структуры (этап 1) и в обзоре композиции
    каждого segment.md (этап 2) — общий контекст визуализации.
    """
    duration = compact["duration_seconds"]
    lines = [
        f"Длительность трека: {duration:.3f} с. "
        f"Частей структуры: {len(compact['structure'])}."
    ]
    for i, part in enumerate(compact["structure"], start=1):
        lines.append(
            f"{i}. «{part['label']}» {part['start']:.3f}–{part['end']:.3f} с "
            f"({part['duration']:.3f} с)"
        )
    labels = [p["label"] for p in compact["structure"]]
    if len(labels) > 1 and len(set(labels)) < len(labels):
        lines.append(
            "Метки частей повторяются — так в музыкальных произведениях "
            "повторяются куплеты и припевы."
        )
    return lines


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


def build_composition_overview(compact: dict[str, Any]) -> str:
    """Полный обзор композиции для 000-segment.md: темп, все части
    структуры. Общий контекст всей работы — визуализация опирается
    не только на локальные музыкальные детали сегмента."""
    tempo = "темп не определён"
    if compact["bpm"]:
        tempo = f"{compact['bpm']:g} BPM"
        if compact["bar_interval_seconds"]:
            tempo += (
                f" (доля ≈ {compact['beat_interval_seconds']:.3f} с, "
                f"такт ≈ {compact['bar_interval_seconds']:.3f} с)"
            )
    header = f"- Темп: {tempo}."
    return "\n".join([header] + structure_overview_lines(compact))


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

    # Ожидаемое количество фрагментов: диапазон 3–15 с, средний ~9 с.
    expected = max(1, round(duration / 9.0))
    min_count = max(1, math.ceil(duration / 15.0))
    max_count = max(min_count, math.floor(duration / 3.0))
    cut_points_text = format_time_list(compact["cut_points_seconds"])

    # Разнообразие длительностей: базовый размер — два такта, иногда
    # один с половиной такта и три-четыре такта.
    if compact["bar_interval_seconds"]:
        b = compact["bar_interval_seconds"]
        short_sec = max(3.0, round(1.5 * b, 1))
        variety_text = (
            "- РАЗНООБРАЗИЕ ДЛИТЕЛЬНОСТЕЙ — минимум 20% сегментов: базовая\n"
            f"  длина сегмента на этом темпе — два такта (≈ {2 * b:.1f} с).\n"
            f"  КАЖДЫЙ ПЯТЫЙ сегмент ОБЯЗАН отличаться от базовой длины:\n"
            f"  короче — примерно полтора такта (≈ {short_sec:.1f} с,\n"
            f"  короче минимума в 3 с опускаться нельзя) или длиннее —\n"
            f"  три-четыре такта (≈ {3 * b:.1f}–{4 * b:.1f} с). План, где\n"
            "  более 80% сегментов имеют почти одинаковую длительность,\n"
            "  будет отклонён как монотонный."
        )
    else:
        variety_text = (
            "- РАЗНООБРАЗИЕ ДЛИТЕЛЬНОСТЕЙ — минимум 20% сегментов: чередуй\n"
            "  короткие (3–5 с), средние (6–9 с) и длинные (10–15 с)\n"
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

- МАКСИМУМ: длительность любого фрагмента — не более 15 секунд.
  Фрагмент длиннее 15 секунд недопустим.
- МИНИМУМ: не менее 3 секунд.
- ДИАПАЗОН: варьируй длительности от 3 до 15 секунд.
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


def position_in_part(
    part_start: float, part_end: float,
    seg_start: float, seg_end: float, tol: float = 0.05,
) -> str:
    """Позиция сегмента относительно части структуры трека."""
    if seg_start <= part_start + tol and seg_end >= part_end - tol:
        return "покрывает часть целиком"
    if seg_start <= part_start + tol:
        return "начало части"
    if seg_end >= part_end - tol:
        return "конец части"
    return "середина части"


def build_music_section(compact: dict[str, Any], seg: dict) -> str:
    """Общая информация о композиции, место сегмента в ней и музыкальные
    детали сегмента: затрагиваемые части структуры, доли, начала тактов."""
    duration = compact["duration_seconds"]
    start, end = seg["start"], seg["end"]

    pct = start / duration if duration else 0.0
    if pct < 0.15:
        place = "начало трека"
    elif pct > 0.85:
        place = "конец трека"
    else:
        place = "середина трека"

    tempo = "темп не определён"
    if compact["bpm"]:
        tempo = f"{compact['bpm']:g} BPM"
        if compact["bar_interval_seconds"]:
            tempo += (
                f" (доля ≈ {compact['beat_interval_seconds']:.3f} с, "
                f"такт ≈ {compact['bar_interval_seconds']:.3f} с)"
            )

    lines = [
        f"- Длительность трека: {duration:.3f} с; {tempo}.",
        f"- Сегмент {start:.3f}–{end:.3f} с — {place} ({pct:.0%} трека).",
    ]

    structure = compact["structure"]
    touched = [
        (i, part) for i, part in enumerate(structure, start=1)
        if part["end"] > start + 0.01 and part["start"] < end - 0.01
    ]
    if touched:
        lines.append(
            f"- Части структуры, которые затрагивает сегмент "
            f"(всего частей в треке: {len(structure)}):"
        )
        for i, part in touched:
            pos = position_in_part(
                part["start"], part["end"], start, end
            )
            lines.append(
                f"  - «{part['label']}» "
                f"({part['start']:.3f}–{part['end']:.3f} с), "
                f"{i}-я из {len(structure)}; сегмент — {pos}."
            )

    beats = [b for b in compact["beats_seconds"] if start <= b < end]
    lines.append(
        f"- Доли внутри сегмента (сек): {format_time_list(beats)}"
    )
    downbeats = [
        d for d in compact["downbeats_seconds"] if start <= d < end
    ]
    lines.append(
        f"- Начала тактов внутри сегмента (сек): "
        f"{format_time_list(downbeats)}"
    )
    return "\n".join(lines)


def build_overview_md(compact: dict[str, Any], voice_lines: list[dict]) -> str:
    """Markdown-файл общего описания {basename}-000-segment.md:
    обзор всей композиции и вся озвучка — общий контекст для
    визуализации всех сегментов."""
    sections = ["# Обзор композиции", "", build_composition_overview(compact)]
    if voice_lines:
        sections += [
            "", "# Обзор озвучки", "",
            f"Всего строк озвучки: {len(voice_lines)}. "
            f"Длительность речи: {voice_lines[-1]['end']:.3f} с.",
            "", build_voice_table(voice_lines),
        ]
    return "\n".join(sections) + "\n"


def build_segment_md(
    compact: dict[str, Any],
    voice_lines: list[dict],
    number: int,
    total: int,
    seg: dict,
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
        f"## Место сегмента в музыкальной композиции\n\n"
        f"{build_music_section(compact, seg)}\n\n"
        f"## Место сегмента в озвучке\n\n"
        f"{format_voice_section(voice_lines, start, end)}\n"
    )


def run_segmentation(
    prompt: str,
    compact: dict[str, Any],
    voice_path: Path,
    folder: Path,
    basename: str,
    base_url: str,
    model: str,
    api_key: str,
) -> list[Path]:
    """Этап 2: план границ сегментов + файлы {basename}-{num}-segment.md."""
    voice_md = voice_path.read_text(encoding="utf-8").strip()
    if not voice_md:
        raise ValueError(f"Файл озвучки пуст: {voice_path}")
    voice_lines = parse_voice(voice_md)

    # Контракт проекта: voice.md приклеивается в конец системного промпта
    # (секция ТРАНСКРИПЦИЯ ПЕСНИ должна оставаться последней).
    system_prompt = f"{prompt}\n\n{voice_md}"
    client = make_client(base_url, api_key)
    debug_dir = folder / f"{basename}-llm-requests"

    plan = request_plan(client, model, system_prompt, debug_dir)

    # Файл общего описания: обзор композиции и вся озвучка
    # (000-segment.md) — общий контекст для visualize.py.
    overview_path = folder / f"{basename}-000-segment.md"
    overview_path.write_text(
        build_overview_md(compact, voice_lines), encoding="utf-8"
    )
    print(f"  [000/{len(plan)}] {overview_path.name} (общий обзор)")

    paths: list[Path] = []
    for number, seg in enumerate(plan, start=1):
        path = folder / f"{basename}-{number:03d}-segment.md"
        path.write_text(
            build_segment_md(compact, voice_lines, number, len(plan), seg),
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
            "План границ сегментов музыкального клипа и файлы segment.md."
        )
    )
    parser.add_argument("music_json", type=Path, help="All-in-one music analysis JSON")
    parser.add_argument(
        "-o", "--output", type=Path, default=Path("music-to-video-prompt.md"),
        help="Output prompt file (default: music-to-video-prompt.md)"
    )
    parser.add_argument(
        "--voice", type=Path,
        help="Файл транскрипции voice.md (по умолчанию {folder}/{basename}-voice.md)",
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

    if not args.music_json.is_file():
        parser.error(f"Файл не найден: {args.music_json}")

    try:
        compact = compact_music_data(
            json.loads(args.music_json.read_text(encoding="utf-8"))
        )
        prompt = build_prompt(args.music_json)
        args.output.parent.mkdir(parents=True, exist_ok=True)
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

    if args.prompt_only:
        return 0

    basename = args.music_json.stem
    folder = args.folder or args.output.parent
    voice_path = args.voice or folder / f"{basename}-voice.md"
    if not voice_path.is_file():
        parser.error(f"Файл озвучки не найден: {voice_path}")

    print(f"Model:  {args.model}")
    try:
        paths = run_segmentation(
            prompt, compact, voice_path.resolve(), folder.resolve(),
            basename, args.base_url, args.model, args.api_key,
        )
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"Ошибка сегментации: {exc}", file=sys.stderr)
        return 1

    print(f"Segments: {len(paths)} файлов *-segment.md в {folder}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())