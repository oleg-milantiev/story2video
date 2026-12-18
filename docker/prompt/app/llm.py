#!/usr/bin/env python3
"""
Общая библиотека LLM-скриптов пайплайна prompt.

Используется план-скриптами (plan_music.py, plan_voice.py — этап плана
границ сегментов, инструмент `plan`) и visualize.py (описание сегментов,
инструмент `fragment`). Сюда вынесены:

- клиент OpenAI и отладочные дампы запросов;
- разбор voice.md, форматирование и парсинг таймингов;
- схема, валидация и ретраи плана сегментов (инструмент `plan`);
- схема, валидация и ретраи описания персонажей (инструмент `character`);
- описание пересечения сегмента с голосом для segment.md.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

# openai импортируется лениво в make_client(), чтобы генерация промптов
# (--prompt-only) работала без установленного openai.

# Сколько раз переспрашиваем модель при ошибках валидации.
MAX_VALIDATION_RETRIES = 5

# Проверка разнообразия длительностей плана: если доминирующая
# длительность встречается слишком часто, план считается монотонным
# и отправляется на пересдачу модели.
UNIFORMITY_TOLERANCE = 0.3  # сегменты «одной длины» с разбросом ±0.3 с
MAX_UNIFORM_RATIO = 0.8    # не более 80% сегментов одной длины

# Строка транскрипции: [HH:MM:SS.mmm - HH:MM:SS.mmm] текст.
VOICE_LINE_RE = re.compile(
    r"\[(\d{2}):(\d{2}):(\d{2}\.\d{3})\s*-\s*"
    r"(\d{2}):(\d{2}):(\d{2}\.\d{3})\]\s*(.*)"
)

# Заголовок тайминга сегмента/фрагмента: [HH:MM:SS.mmm - HH:MM:SS.mmm | …].
TIME_HEADER_RE = re.compile(
    r"\[(\d{2}):(\d{2}):(\d{2}\.\d{3})\s*-\s*"
    r"(\d{2}):(\d{2}):(\d{2}\.\d{3})\s*\|"
)

CHARACTER_TOOL_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "character",
            "description": (
                "Описание персонажа для консистентного ролика: кто это "
                "и его визуальные параметры."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": (
                            "Короткое имя персонажа на русском: кто это "
                            "(например «Парень», «Девушка», «Лошадка», "
                            "«Красный грузовик»)."
                        ),
                    },
                    "type": {
                        "type": "string",
                        "description": (
                            "Тип персонажа: человек, животное, транспорт, "
                            "предмет, другое."
                        ),
                    },
                    "role": {
                        "type": "string",
                        "description": (
                            "Роль в повествовании песни на русском: где "
                            "и как персонаж проходит через сюжет."
                        ),
                    },
                    "description": {
                        "type": "string",
                        "description": (
                            "Визуальное описание на русском, достаточное для "
                            "генерации однозначного промпта: для человека — "
                            "возраст, рост, телосложение, лицо, ЦВЕТ ГЛАЗ, "
                            "цвет и длина волос, причёска, одежда (верх, "
                            "низ, обувь), аксессуары, приметы; для животного "
                            "— порода, окрас, размер; для транспорта — "
                            "марка, цвет, тип; для предмета — форма, цвет, "
                            "фактура."
                        ),
                    },
                },
                "required": ["name", "type", "role", "description"],
                "additionalProperties": False,
            },
        },
    }
]

PLAN_TOOL_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "plan",
            "description": (
                "План сегментов песни: только тайминги границ, "
                "без описаний."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "segments": {
                        "type": "array",
                        "description": "Сегменты в хронологическом порядке.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "start": {
                                    "type": "number",
                                    "description": "Начало сегмента, секунды.",
                                },
                                "end": {
                                    "type": "number",
                                    "description": "Конец сегмента, секунды.",
                                },
                            },
                            "required": ["start", "end"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["segments"],
                "additionalProperties": False,
            },
        },
    }
]


def parse_timestamp(h: str, m: str, s: str) -> float:
    return int(h) * 3600 + int(m) * 60 + float(s)


def seconds_to_timestamp(sec: float) -> str:
    """Секунды в формат ЧЧ:ММ:СС.мс."""
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec - h * 3600 - m * 60
    return f"{h:02d}:{m:02d}:{s:06.3f}"


def parse_time_header(text: str) -> tuple[float, float]:
    """Первое совпадение тайминга [HH:MM:SS.mmm - HH:MM:SS.mmm | …]."""
    m = TIME_HEADER_RE.search(text)
    if not m:
        raise ValueError(
            "В тексте нет тайминга [HH:MM:SS.mmm - HH:MM:SS.mmm | …]."
        )
    h1, m1, s1, h2, m2, s2 = m.groups()
    return (
        round(parse_timestamp(h1, m1, s1), 3),
        round(parse_timestamp(h2, m2, s2), 3),
    )


def get_basename(path: Path) -> str:
    """Basename без суффикса -voice."""
    return re.sub(r"-voice$", "", path.stem, flags=re.IGNORECASE)


def make_client(base_url: str, api_key: str):
    from openai import OpenAI

    return OpenAI(api_key=api_key, base_url=base_url)


def parse_voice(voice_md: str) -> list[dict]:
    """Строки транскрипции с таймингами и текстом."""
    lines = []
    for raw in voice_md.splitlines():
        raw = raw.strip()
        m = VOICE_LINE_RE.match(raw)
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
        raise ValueError(
            "В voice.md нет ни одной строки с таймингами "
            "[HH:MM:SS.mmm - HH:MM:SS.mmm]."
        )
    return lines


def find_gaps(lines: list[dict], min_gap: float = 0.3) -> list[tuple[float, float]]:
    """Паузы между строками озвучки (промежутки без речи)."""
    gaps = []
    for prev, nxt in zip(lines, lines[1:]):
        gap = nxt["start"] - prev["end"]
        if gap >= min_gap:
            gaps.append((prev["end"], nxt["start"]))
    return gaps


def pick_voice(voice_lines: list[dict], start: float, end: float) -> str:
    """Строка озвучки с наибольшим пересечением с фрагментом."""
    best = ""
    best_overlap = 0.0
    for line in voice_lines:
        overlap = min(end, line["end"]) - max(start, line["start"])
        if overlap > best_overlap:
            best_overlap = overlap
            best = line["text"].strip()
    return best


def request_tool(
    client: OpenAI,
    model: str,
    system_prompt: str,
    user: str,
    tools: list[dict],
) -> dict:
    """Один запрос к LLM с обязательным вызовом инструмента.

    Возвращает аргументы первого tool-вызова (словарь). Ошибки
    (нет вызова, некорректный JSON) — ValueError для ретрая.
    """
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user},
        ],
        tools=tools,
        tool_choice="required",
        parallel_tool_calls=False,
    )
    message = response.choices[0].message
    if not message.tool_calls:
        raise ValueError("LLM не вернула вызов инструмента.")
    try:
        args = json.loads(message.tool_calls[0].function.arguments or "{}")
    except json.JSONDecodeError as exc:
        raise ValueError(f"Некорректный JSON в ответе ({exc})")
    if not isinstance(args, dict):
        raise ValueError("Ответ инструмента не является объектом.")
    return args


def validate_plan(args: dict) -> list[dict]:
    """Валидация аргументов инструмента plan; ошибки — ValueError."""
    segments = args.get("segments")
    if not isinstance(segments, list) or not segments:
        raise ValueError("В плане сегментов пустой массив.")

    plan = []
    for item in segments:
        try:
            start = float(item["start"])
            end = float(item["end"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("В сегментах плана нет полей start/end (числа).")
        if end <= start:
            raise ValueError(f"Некорректный тайминг плана: {start} – {end}")
        plan.append({"start": round(start, 3), "end": round(end, 3)})
    plan.sort(key=lambda s: s["start"])

    if abs(plan[0]["start"]) > 0.05:
        raise ValueError(
            f"План начинается не с 0.0 "
            f"(первый segment.start = {plan[0]['start']})"
        )
    for prev, nxt in zip(plan, plan[1:]):
        if abs(prev["end"] - nxt["start"]) > 0.05:
            raise ValueError(
                f"Пропуск или наложение в плане: {prev['end']} -> {nxt['start']}"
            )
    for seg in plan:
        dur = seg["end"] - seg["start"]
        if dur < 3 or dur > 15:
            print(
                f"  предупреждение: сегмент {seg['start']:.3f}–{seg['end']:.3f} "
                f"({dur:.3f} с) вне диапазона 3–15 с"
            )
    return plan


def uniform_duration_ratio(
    plan: list[dict], tolerance: float = UNIFORMITY_TOLERANCE
) -> float:
    """Доля сегментов, длительности которых группируются вокруг одной.

    Для каждой длительности плана считается, сколько сегментов попадают
    в коридор ±tolerance; возвращается максимальная доля.
    """
    durations = [round(s["end"] - s["start"], 3) for s in plan]
    if not durations:
        return 1.0
    best = max(
        sum(1 for d in durations if abs(d - base) <= tolerance)
        for base in durations
    )
    return best / len(durations)


def merge_uniform_segments(
    plan: list[dict], tolerance: float = UNIFORMITY_TOLERANCE
) -> list[dict]:
    """Детерминированно вносит разнообразие: объединяет соседние сегменты
    почти одинаковой длительности (результат ≤ 15 с), пока доля
    монотонных сегментов не станет ≤ MAX_UNIFORM_RATIO."""
    segments = [dict(s) for s in plan]
    while len(segments) > 1:
        ratio = uniform_duration_ratio(segments, tolerance)
        if ratio <= MAX_UNIFORM_RATIO:
            break
        merged = False
        for i in range(len(segments) - 1):
            a, b = segments[i], segments[i + 1]
            dur_a = a["end"] - a["start"]
            dur_b = b["end"] - b["start"]
            if abs(dur_a - dur_b) <= tolerance and dur_a + dur_b <= 15:
                segments[i] = {"start": a["start"], "end": b["end"]}
                del segments[i + 1]
                merged = True
                break
        if not merged:
            break
    return segments


def request_plan(
    client: OpenAI,
    model: str,
    system_prompt: str,
) -> list[dict]:
    """План границ сегментов, с ретраями при ошибках валидации
    и монотонности. Если разнообразия так и не добились — детерминированно
    объединяем соседние одинаковые сегменты."""
    user = "Составь план сегментов."
    last_error = ""
    fallback_plan: list[dict] | None = None
    for attempt in range(1, MAX_VALIDATION_RETRIES + 1):
        print(f"LLM request (план сегментов, попытка {attempt})...")
        try:
            args = request_tool(
                client, model, system_prompt, user, PLAN_TOOL_SCHEMA,
            )
            plan = validate_plan(args)
        except ValueError as exc:
            last_error = str(exc)
            print(f"  Ошибка валидации: {last_error}")
            if attempt < MAX_VALIDATION_RETRIES:
                user = (
                    "Составь план сегментов. Прошлый ответ не прошёл "
                    f"валидацию: {last_error}. Исправь ошибку и вызови "
                    "инструмент plan заново."
                )
            continue
        ratio = uniform_duration_ratio(plan)
        if ratio <= MAX_UNIFORM_RATIO:
            return plan
        # План структурно корректен, но монотонен — запоминаем его как
        # запасной и просим модель разнообразить длительности.
        fallback_plan = plan
        last_error = (
            f"план монотонен: {ratio:.0%} сегментов имеют почти одинаковую "
            f"длительность (допустимо не более {MAX_UNIFORM_RATIO:.0%})"
        )
        print(f"  Ошибка валидации: {last_error}")
        if attempt < MAX_VALIDATION_RETRIES:
            user = (
                "Составь план сегментов. Прошлый план не прошёл проверку "
                f"разнообразия: {last_error}. Сделай минимум каждый пятый "
                "сегмент другой длины (1.5–2 раза короче или длиннее), "
                "опираясь на границы частей музыкальной структуры, и вызови "
                "инструмент plan заново."
            )
    if fallback_plan is not None:
        fixed = merge_uniform_segments(fallback_plan)
        print(
            f"  План остался монотонным после {MAX_VALIDATION_RETRIES} "
            f"попыток — детерминированно объединяю соседние одинаковые "
            f"сегменты: {len(fallback_plan)} → {len(fixed)}"
        )
        return fixed
    raise RuntimeError(
        f"План сегментов: {MAX_VALIDATION_RETRIES} попыток, последняя "
        f"ошибка: {last_error}"
    )


# Латиница, допустимая в русских текстах (единичные заимствования,
# которые модель вставляет осознанно); всё остальное — ошибка.
LATIN_ALLOWED = frozenset()


def validate_language(text: str, field: str) -> None:
    """Проверка, что текст написан только по-русски.

    Модель иногда «залипает» и пишет гибриды вроде «miловатый» или
    вставляет английские слова в русский текст («с slightly вытянутым»).
    Ошибка ValueError — для ретрая запроса.
    """
    m = re.search(
        r"[а-яА-ЯёЁ][A-Za-z]+|[A-Za-z]{2,}[а-яА-ЯёЁ]", text
    )
    if m:
        raise ValueError(
            f"Поле '{field}' содержит смешанное кириллицей/латиницей "
            f"слово «{m.group()}» — пиши только на одном языке."
        )
    latin_words = [
        w for w in re.findall(r"[A-Za-z]{3,}", text)
        if w.lower() not in LATIN_ALLOWED
    ]
    if latin_words:
        raise ValueError(
            f"Поле '{field}' содержит английские слова "
            f"«{'», «'.join(latin_words)}» — пиши строго на русском."
        )


def validate_character(args: dict) -> dict:
    """Валидация аргументов инструмента character; ошибки — ValueError."""
    fields = ("name", "type", "role", "description")
    for field in fields:
        value = str(args.get(field, "")).strip()
        if not value:
            raise ValueError(f"Пустое поле '{field}'")
        validate_language(value, field)
    return {field: str(args[field]).strip() for field in fields}


def request_character(
    client,
    model: str,
    system_prompt: str,
    user: str,
    tools: list[dict],
) -> dict:
    """Один персонаж: запрос инструмента `character` с ретраями
    при ошибках валидации полей. Возвращает очищенные поля.
    """
    last_error = ""
    for attempt in range(1, MAX_VALIDATION_RETRIES + 1):
        print(f"LLM request (персонаж, попытка {attempt})...")
        try:
            args = request_tool(client, model, system_prompt, user, tools)
            return validate_character(args)
        except ValueError as exc:
            last_error = str(exc)
            print(f"  Ошибка валидации: {last_error}")
            if attempt < MAX_VALIDATION_RETRIES:
                user = (
                    f"{user}\n\nПрошлый ответ не прошёл валидацию: "
                    f"{last_error}. Исправь ошибку и вызови инструмент "
                    "character заново со всеми четырьмя полями."
                )
    raise RuntimeError(
        f"Персонаж: {MAX_VALIDATION_RETRIES} попыток, последняя "
        f"ошибка: {last_error}"
    )


def build_voice_table(lines: list[dict]) -> str:
    """Человекочитаемая таблица строк транскрипции (общий для
    промптов этапа плана и обзора озвучки в 000-segment.md)."""
    rows = ["| № | Начало, с | Конец, с | Длительность, с | Текст |",
            "|---|-----------|----------|-----------------|-------|"]
    for i, line in enumerate(lines, start=1):
        text = line["text"].replace("|", "\\|")
        rows.append(
            f"| {i} | {line['start']:.3f} | {line['end']:.3f} "
            f"| {line['duration']:.3f} | {text} |"
        )
    return "\n".join(rows)


def voice_overlap(
    voice_lines: list[dict], start: float, end: float, tol: float = 0.05
) -> list[dict]:
    """Строки озвучки, пересекающиеся с сегментом [start, end].

    Для каждой возвращается её номер, тайминг, текст и позиция сегмента
    в строке: «начало фразы», «середина фразы», «конец фразы» или
    «покрывает всю фразу».
    """
    items = []
    for number, line in enumerate(voice_lines, start=1):
        overlap_start = max(start, line["start"])
        overlap_end = min(end, line["end"])
        if overlap_end - overlap_start <= 0.01:
            continue
        covers_start = overlap_start <= line["start"] + tol
        covers_end = overlap_end >= line["end"] - tol
        if covers_start and covers_end:
            position = "покрывает всю фразу"
        elif covers_start:
            position = "начало фразы"
        elif covers_end:
            position = "конец фразы"
        else:
            position = "середина фразы"
        items.append({**line, "number": number, "position": position})
    return items


def format_voice_line(
    item: dict, total: int, prefix: str, position: str = ""
) -> str:
    """Одна строка озвучки в Markdown-описании голоса сегмента."""
    pos = f", сегмент — {position}" if position else ""
    emphasis = "**" if position else ""
    return (
        f"- {emphasis}{prefix}{emphasis}: строка {item['number']} из {total} "
        f"озвучки ({item['start']:.3f}–{item['end']:.3f} с){pos}.\n"
        f"  Текст: {emphasis}«{item['text']}»{emphasis}"
    )


def format_voice_section(
    voice_lines: list[dict], start: float, end: float, tol: float = 0.05
) -> str:
    """Markdown-описание голоса в сегменте для segment.md.

    Если сегмент участвует в озвучке — перечисляются затрагиваемые
    строки (с позицией сегмента в фразе), а также предыдущая и
    следующая строки озвучки для контекста. Если голоса нет —
    предыдущая и следующая строки, чтобы визуализация опиралась
    на соседний текст. Плюс паузы озвучки внутри сегмента."""
    if not voice_lines:
        return "Транскрипция голоса отсутствует."

    overlaps = voice_overlap(voice_lines, start, end)
    parts: list[str] = []

    prev_line = next_line = None
    for number, line in enumerate(voice_lines, start=1):
        if line["end"] <= start + tol:
            prev_line = {**line, "number": number}
        elif line["start"] >= end - tol and next_line is None:
            next_line = {**line, "number": number}

    if not overlaps:
        parts.append(
            "Голос в этом сегменте не звучит — инструментальный фрагмент."
        )
        if prev_line:
            parts.append(format_voice_line(
                prev_line, len(voice_lines), "Предыдущая строка (перед сегментом)"
            ))
        if next_line:
            parts.append(format_voice_line(
                next_line, len(voice_lines), "Следующая строка (после сегмента)"
            ))
        if not prev_line and not next_line:
            parts.append("Строк озвучки вокруг сегмента нет.")
    else:
        if prev_line:
            parts.append(format_voice_line(
                prev_line, len(voice_lines), "Предыдущая строка (до сегмента)"
            ))
        multi = len(overlaps) > 1
        for i, item in enumerate(overlaps, start=1):
            prefix = (
                f"Текущая строка {i} из {len(overlaps)}" if multi
                else "Текущая строка"
            )
            parts.append(format_voice_line(
                item, len(voice_lines), prefix, item["position"]
            ))
        if next_line:
            parts.append(format_voice_line(
                next_line, len(voice_lines), "Следующая строка (после сегмента)"
            ))
    inner_gaps = [
        (g, e) for g, e in find_gaps(voice_lines)
        if g >= start - 0.05 and e <= end + 0.05
    ]
    if inner_gaps:
        gaps_text = "; ".join(f"{g:.3f}–{e:.3f}" for g, e in inner_gaps)
        parts.append(f"- Пауза озвучки внутри сегмента: {gaps_text} с.")
    return "\n".join(parts)