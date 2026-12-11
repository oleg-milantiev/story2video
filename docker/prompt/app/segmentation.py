#!/usr/bin/env python3
"""
Двухэтапная генерация MD-фрагментов видеосцен.

Этап 1: LLM сдаёт план границ сегментов (только тайминги) —
        сохраняется в {basename}-segments.json.
Этап 2: для каждого сегмента отдельный запрос к LLM: описание и
        промпты (inote/iprompt/vnote/vprompt). Контекст уже
        описанных сегментов инкрементируется в запрос.

Требует системный промпт, подготовленный
docker/prompt/app/plan_music.py или docker/prompt/app/plan_voice.py
(к нему приклеивается voice.md).
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

from openai import OpenAI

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
                },
                "required": ["start", "end", "inote", "iprompt", "vnote", "vprompt"],
                "additionalProperties": False,
            },
        },
    }
]

# Instructions for stage 2 (describing a single segment). Appended to
# the system prompt only for fragment requests; the initial prompt from
# prepare_music_to_video_prompt.py / plan_voice.py describe stage 1 (boundaries plan).
FRAGMENT_TASK = """# ОПИСАНИЕ СИГМЕНТА

План границ сегментов уже построен — правила сегментации из системного
промпта применены. Сейчас нужно описать ОДИН переданный сегмент.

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
- Используй контекст предыдущих сегментов из запроса: развивай сцену,
  а не повторяй её дословно.
- Опирайся на транскрипцию: слова с ближайшими таймингами задают
  смысл кадра.
- Добавляй креатив: интересная композиция, выразительный свет и
  цвет, кинематографичные ракурсы, живые детали окружения. Не бойся
  визуальных находок — метафоричные образы, символические предметы,
  неожиданные, но уместные ракурсы и переходы. Креатив должен усиливать
  настроение песни, а не противоречить ему.
- `inote` и `vnote` пиши СТРОГО на русском языке, без вставок на
  других языках (английского и любого иного).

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

Промпты самодостаточны: каждый сегмент генерируется отдельно, но
визуальная непрерывность между ними сохраняется.

Не выводи рассуждения и пояснения — только вызов `fragment` со всеми
шестью полями. Время округляй до 3 знаков."""


MAX_VALIDATION_RETRIES = 5

# Проверка разнообразия длительностей плана: если доминирующая
# длительность встречается слишком часто, план считается монотонным
# и отправляется на пересдачу модели.
UNIFORMITY_TOLERANCE = 0.3  # сегменты «одной длины» с разбросом ±0.3 с
MAX_UNIFORM_RATIO = 0.8    # не более 80% сегментов одной длины


def uniform_duration_ratio(plan: list[dict], tolerance: float = UNIFORMITY_TOLERANCE) -> float:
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


def get_basename(path: Path) -> str:
    """Basename без суффикса -voice."""
    return re.sub(r"-voice$", "", path.stem, flags=re.IGNORECASE)


def seconds_to_timestamp(sec: float) -> str:
    """Секунды в формат ЧЧ:ММ:СС.мс."""
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec - h * 3600 - m * 60
    return f"{h:02d}:{m:02d}:{s:06.3f}"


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


def pick_voice(voice_lines: list[str], start: float, end: float) -> str:
    """Строки озвучки с наибольшим пересечением с фрагментом."""
    best = ""
    best_overlap = 0.0
    for line in voice_lines:
        m = re.match(
            r"\[(\d{2}):(\d{2}):(\d{2}\.\d{3})\s*-\s*"
            r"(\d{2}):(\d{2}):(\d{2}\.\d{3})\]\s*(.*)",
            line,
        )
        if not m:
            continue
        h1, m1, s1, h2, m2, s2, text = m.groups()
        line_start = int(h1) * 3600 + int(m1) * 60 + float(s1)
        line_end = int(h2) * 3600 + int(m2) * 60 + float(s2)
        overlap = min(end, line_end) - max(start, line_start)
        if overlap > best_overlap:
            best_overlap = overlap
            best = text.strip()
    return best


def merge_uniform_segments(plan: list[dict], tolerance: float = UNIFORMITY_TOLERANCE) -> list[dict]:
    """Детерминированно вносит разнообразие: объединяет соседние сегменты
    почти одинаковой длительности (результат ≤ 10 с), пока доля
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
            if abs(dur_a - dur_b) <= tolerance and dur_a + dur_b <= 10:
                segments[i] = {"start": a["start"], "end": b["end"]}
                del segments[i + 1]
                merged = True
                break
        if not merged:
            break
    return segments


def _request_plan_once(
    client: OpenAI, model: str, system_prompt: str, user: str
) -> list[dict]:
    """Один запрос плана; ошибки валидации — ValueError для ретрая."""
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user},
        ],
        tools=PLAN_TOOL_SCHEMA,
        tool_choice="required",
        parallel_tool_calls=False,
    )
    message = response.choices[0].message
    if not message.tool_calls:
        raise ValueError("LLM не вернула план сегментов.")

    try:
        args = json.loads(message.tool_calls[0].function.arguments or "{}")
    except json.JSONDecodeError as exc:
        raise ValueError(f"План сегментов: некорректный JSON в ответе ({exc})")
    if not isinstance(args, dict):
        raise ValueError("План сегментов: ответ не является объектом.")
    segments = args.get("segments")
    if not isinstance(segments, list) or not segments:
        raise ValueError("В плане сегментов пустой массив.")

    plan = []
    for item in segments:
        try:
            start = float(item["start"])
            end = float(item["end"])
        except (KeyError, TypeError, ValueError):
            raise ValueError(
                "В сегментах плана нет полей start/end (числа)."
            )
        if end <= start:
            raise ValueError(
                f"Некорректный тайминг плана: {start} – {end}"
            )
        plan.append({"start": round(start, 3), "end": round(end, 3)})
    plan.sort(key=lambda s: s["start"])

    if abs(plan[0]["start"]) > 0.05:
        raise ValueError(
            f"План начинается не с 0.0 (первый segment.start = {plan[0]['start']})"
        )
    for prev, nxt in zip(plan, plan[1:]):
        if abs(prev["end"] - nxt["start"]) > 0.05:
            raise ValueError(
                f"Пропуск или наложение в плане: "
                f"{prev['end']} -> {nxt['start']}"
            )
    for seg in plan:
        dur = seg["end"] - seg["start"]
        if dur < 2 or dur > 10:
            print(
                f"  предупреждение: сегмент {seg['start']:.3f}–{seg['end']:.3f} "
                f"({dur:.3f} с) вне диапазона 2–10 с"
            )
    return plan


def request_plan(client: OpenAI, model: str, system_prompt: str) -> list[dict]:
    """Этап 1: план границ сегментов, с ретраями при ошибках валидации
    и монотонности. Если разнообразия так и не добились — детерминированно
    объединяем соседние одинаковые сегменты."""
    user = "Составь план сегментов."
    last_error = ""
    fallback_plan: list[dict] | None = None
    for attempt in range(1, MAX_VALIDATION_RETRIES + 1):
        print(f"LLM request #1 (план сегментов, попытка {attempt})...")
        try:
            plan = _request_plan_once(client, model, system_prompt, user)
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


def request_fragment(
    client: OpenAI,
    model: str,
    system_prompt: str,
    number: int,
    total: int,
    seg: dict,
    context_lines: list[str],
) -> dict:
    """Этап 2: описание одного сегмента с контекстом предыдущих."""
    context = (
        "\n".join(context_lines)
        if context_lines
        else "Предыдущих сегментов нет — начинается клип."
    )
    user = (
        f"Сегмент {number} из {total}: {seg['start']:.3f} – {seg['end']:.3f} "
        f"({seg['end'] - seg['start']:.3f} с).\n\n"
        f"Контекст предыдущих сегментов (тайминг и описание):\n{context}\n\n"
        "Опиши этот сегмент: вызови инструмент fragment."
    )

    last_error = ""
    for attempt in range(1, MAX_VALIDATION_RETRIES + 1):
        print(
            f"LLM request #{number + 1} (сегмент {number}/{total}, "
            f"попытка {attempt})..."
        )
        try:
            data = _request_fragment_once(
                client, model, system_prompt, user
            )
            # Границы сегмента диктует план, а не модель.
            data["start"] = seg["start"]
            data["end"] = seg["end"]
            return data
        except ValueError as exc:
            last_error = str(exc)
            print(f"  Ошибка валидации: {last_error}")
            if attempt < MAX_VALIDATION_RETRIES:
                user = (
                    f"Сегмент {number} из {total}: {seg['start']:.3f} – "
                    f"{seg['end']:.3f}.\n\n"
                    f"Контекст предыдущих сегментов (тайминг и описание):\n"
                    f"{context}\n\n"
                    f"Прошлый ответ не прошёл валидацию: {last_error}. "
                    "Исправь ошибку и вызови инструмент fragment заново, "
                    f"со всеми шестью полями."
                )
    raise RuntimeError(
        f"Сегмент {number}: {MAX_VALIDATION_RETRIES} попыток, "
        f"последняя ошибка: {last_error}"
    )


def _request_fragment_once(
    client: OpenAI,
    model: str,
    system_prompt: str,
    user: str,
) -> dict:
    """Один запрос описания сегмента; ошибки валидации — ValueError."""
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user},
        ],
        tools=TOOL_SCHEMA,
        tool_choice="required",
        parallel_tool_calls=False,
    )
    message = response.choices[0].message
    if not message.tool_calls:
        raise ValueError("LLM не вернула описание сегмента.")

    try:
        data = json.loads(message.tool_calls[0].function.arguments or "{}")
    except json.JSONDecodeError as exc:
        raise ValueError(f"Некорректный JSON в ответе ({exc})")
    if not isinstance(data, dict) or "start" not in data or "end" not in data:
        raise ValueError("В ответе нет полей start/end")
    for field in ("inote", "iprompt", "vnote", "vprompt"):
        if not str(data.get(field, "")).strip():
            raise ValueError(f"Пустое поле '{field}'")

    return data


def main():
    parser = argparse.ArgumentParser(
        description="Разбиение озвученного сценария на видеосцены."
    )
    parser.add_argument("input", type=Path, help="Файл озвучки voice.md.")
    parser.add_argument(
        "--prompt", "-p", required=True, help="Файл системного промпта (.md)."
    )
    parser.add_argument(
        "--base-url", default=os.getenv("OPENAI_BASE_URL", "http://localhost:8080/v1")
    )
    parser.add_argument(
        "--model", default=os.getenv("OPENAI_MODEL", "qwen3.6-35b-a3b-ud-q4_k_m")
    )
    parser.add_argument("--api-key", default=os.getenv("OPENAI_API_KEY", "EMPTY"))

    args = parser.parse_args()

    input_path = args.input.resolve()
    if not input_path.is_file():
        parser.error(f"Файл не найден: {input_path}")

    voice_md = input_path.read_text(encoding="utf-8").strip()
    if not voice_md:
        parser.error("Файл озвучки пуст.")

    system_prompt = Path(args.prompt).read_text(encoding="utf-8").strip()
    system_prompt = f"{system_prompt}\n\n{voice_md}"
    # For the second stage, add the fragment description to the system prompt.
    fragment_system_prompt = f"{system_prompt}\n\n{FRAGMENT_TASK}"

    client = OpenAI(api_key=args.api_key, base_url=args.base_url)

    basename = get_basename(input_path)
    folder = input_path.parent

    print(f"Input:  {input_path.name}")
    print(f"Output: {folder}")
    print(f"Model:  {args.model}")

    # Этап 1: план границ.
    plan = request_plan(client, args.model, system_prompt)
    duration = plan[-1]["end"]

    segments_path = folder / f"{basename}-segments.json"
    segments_path.write_text(
        json.dumps(
            {"duration": duration, "segments": plan},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(
        f"Segments: {segments_path.name} "
        f"({len(plan)} шт., 0.000 – {duration:.3f} s)"
    )

    # Этап 2: описание каждого сегмента отдельно.
    voice_lines = [
        line.strip() for line in voice_md.splitlines() if line.strip()
    ]
    context_lines: list[str] = []

    for number, seg in enumerate(plan, start=1):
        print(
            f"\n[{number}/{len(plan)}] "
            f"{seg['start']:.3f} – {seg['end']:.3f} "
            f"({seg['end'] - seg['start']:.3f} s)"
        )
        data = request_fragment(
            client, args.model, fragment_system_prompt, number, len(plan), seg,
            context_lines,
        )
        voice = pick_voice(
            voice_lines, float(data["start"]), float(data["end"])
        )
        write_fragment(folder, basename, number, data, voice=voice)
        print(f"  inote: {data['inote']}")
        context_lines.append(
            f"{seg['start']:.3f}–{seg['end']:.3f}: "
            f"{data['inote']} {data['vnote']}"
        )

    print(f"\nГотово! Сохранено фрагментов: {len(plan)}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        sys.exit(130)
    except Exception as exc:
        print(f"\nERROR: {exc}", file=sys.stderr)
        sys.exit(1)