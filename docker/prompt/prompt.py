#!/usr/bin/env python3

import argparse
import json
import os
import re
import sys
from pathlib import Path

from openai import OpenAI


PROMPT_DIR = Path(__file__).resolve().parent / "prompt"


def _list_prompt_files() -> list[str]:
    """Возвращает отсортированный список имён .md файлов в prompt/."""
    return sorted(
        p.name for p in PROMPT_DIR.iterdir()
        if p.is_file() and p.suffix == ".md"
    )


def load_prompt(prompt_name: str | None = None) -> str:
    """Загружает системный промпт из prompt/.

    Если *prompt_name* не указан, берётся первый файл по алфавиту.
    Возвращает stripped-текст без ведущих/концевых пустых строк.
    """
    files = _list_prompt_files()

    if not files:
        raise FileNotFoundError(
            f"В директории {PROMPT_DIR} не найдено .md файлов."
        )

    if prompt_name is None:
        prompt_name = files[0]
        print(f"[prompt] выбран: {prompt_name} (по умолчанию)")
    else:
        # Ищем точное совпадение или первый файл, начинающийся с имени
        matched = [
            f for f in files if f.startswith(prompt_name)
        ]
        if not matched:
            available = ", ".join(files)
            raise FileNotFoundError(
                f"Не найден промпт: {prompt_name}\n"
                f"Доступные: {available}"
            )
        prompt_name = matched[0]
        print(f"[prompt] выбран: {prompt_name}")

    return (
        PROMPT_DIR / prompt_name
    ).read_text(encoding="utf-8").strip()


SYSTEM_PROMPT = load_prompt()


TOOL_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "fragment",
            "description": "Создать описание и промпты для одной видеосцены.",
            "parameters": {
                "type": "object",
                "properties": {
                    "inote": {
                        "type": "string",
                        "description": "Подробное описание стартового изображения на русском языке с таймингом в начале."
                    },
                    "iprompt": {
                        "type": "string",
                        "description": "Готовый промпт на английском языке для Qwen Image 2.1 Turbo."
                    },
                    "vnote": {
                        "type": "string",
                        "description": "Описание видеосцены на русском языке с таймингом в начале."
                    },
                    "vprompt": {
                        "type": "string",
                        "description": "Готовый промпт на английском языке для LTX-2.5."
                    }
                },
                "required": [
                    "inote",
                    "iprompt",
                    "vnote",
                    "vprompt"
                ],
                "additionalProperties": False
            }
        }
    }
]


TIMING_RE = re.compile(
    r"\[(\d{2}:\d{2}:\d{2}\.\d{3})\s*-\s*"
    r"(\d{2}:\d{2}:\d{2}\.\d{3})\s*\|\s*"
    r"(\d+(?:\.\d+)?)\s*sec\]"
)




def get_basename(path: Path) -> str:
    """Извлекает basename, убирая суффикс -voice."""
    name = path.stem
    return re.sub(r"-voice$", "", name, flags=re.IGNORECASE)


def ts_to_seconds(timestamp: str) -> float:
    """Конвертирует ЧЧ:ММ:СС.мс в секунды."""
    parts = timestamp.split(":")
    h = int(parts[0])
    m = int(parts[1])
    s_parts = parts[2].split(".")
    s = int(s_parts[0])
    ms = int(s_parts[1]) if len(s_parts) > 1 else 0
    return h * 3600 + m * 60 + s + ms / 1000


def parse_voice_md(text: str) -> list:
    """Парсит MD-формат транскрипции в список сегментов.

    Формат: [ЧЧ:ММ:СС.мс - ЧЧ:ММ:СС.мс] текст
    """
    SEGMENT_RE = re.compile(
        r"^\[(\d{2}:\d{2}:\d{2}\.\d{3})\s*-\s*(\d{2}:\d{2}:\d{2}\.\d{3})\]\s+(.+)$"
    )
    segments = []
    for line in text.strip().splitlines():
        line = line.strip()
        if not line:
            continue
        m = SEGMENT_RE.match(line)
        if m:
            segments.append({
                "start": ts_to_seconds(m.group(1)),
                "end": ts_to_seconds(m.group(2)),
                "text": m.group(3).strip(),
            })
    return segments


def segments_for_llm(segments: list) -> str:
    """Возвращает сегменты в виде текста для вставки в промпт LLM."""
    return "\n".join(
        f"[{seg['start']:.3f} - {seg['end']:.3f}] {seg['text']}"
        for seg in segments
    )


def extract_timing(description: str, field_name="описания"):
    match = TIMING_RE.search(description)

    if not match:
        raise ValueError(
            f"В {field_name} отсутствует корректный тайминг. "
            f"Ожидается формат [ЧЧ:ММ:СС.мс - ЧЧ:ММ:СС.мс | X.XX sec]. "
            f"Найдено: {description[:200]}"
        )

    start = match.group(1)
    end = match.group(2)

    def to_seconds(timestamp):
        h, m, rest = timestamp.split(":")
        s, ms = rest.split(".")
        return (
            int(h) * 3600
            + int(m) * 60
            + int(s)
            + int(ms) / 1000
        )

    start_seconds = to_seconds(start)
    end_seconds = to_seconds(end)

    return start_seconds, end_seconds


def validate_fragment(data: dict, last_segment_end: float):
    required = [
        "inote",
        "iprompt",
        "vnote",
        "vprompt",
    ]

    for field in required:
        val = data.get(field)
        if not isinstance(val, str) or not val.strip():
            raise ValueError(
                f"Пустое или отсутствующее поле '{field}'. "
                f"Значение: {repr(val)[:100]}"
            )

    image_timing = extract_timing(data["inote"], "inote")
    video_timing = extract_timing(data["vnote"], "vnote")

    if image_timing != video_timing:
        img_start, img_end = image_timing
        vid_start, vid_end = video_timing
        raise ValueError(
            f"Тайминги не совпадают:\n"
            f"  inote: [{img_start:.3f} - {img_end:.3f}]\n"
            f"  vnote: [{vid_start:.3f} - {vid_end:.3f}]\n"
            f"Они должны быть идентичны."
        )

    start, end = image_timing

    # Проверка: фрагмент за пределами последнего сегмента
    if start >= last_segment_end + 0.01:
        raise ValueError(
            f"Фрагмент выходит за пределы исходной озвучки. "
            f"Последний сегмент заканчивается на {last_segment_end:.3f} сек, "
            f"но фрагмент начинается на {start:.3f} сек. "
            f"Всё содержимое уже обработано — это конец."
        )

    return image_timing


def save_attempt_question(folder: Path, basename: str, fragment_number: int, try_num: int, messages: list):
    """Сохраняет промпт (messages) в {basename}-{N}-prompt-question-{try}.md."""
    path = folder / f"{basename}-{fragment_number:03d}-prompt-question-{try_num}.md"
    path.write_text(
        json.dumps(messages, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def save_attempt_answer(folder: Path, basename: str, fragment_number: int, try_num: int, answer):
    """Сохраняет ответ LLM в {basename}-{N}-prompt-answer-{try}.md."""
    path = folder / f"{basename}-{fragment_number:03d}-prompt-answer-{try_num}.md"
    data = {
        "content": answer.content,
        "role": answer.role,
        "tool_calls": [
            {
                "id": tc.id,
                "function": {
                    "name": tc.function.name,
                    "arguments": tc.function.arguments,
                },
            }
            for tc in (answer.tool_calls or [])
        ],
    }
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def strip_reasoning(msg: dict) -> dict:
    """Удаляет поля reasoning и reasoning_content из сообщения (экономит контекст)."""
    return {
        k: v for k, v in msg.items()
        if k not in ("reasoning", "reasoning_content")
    }


def _llm_request(client, messages):
    """Выполняет запрос к LLM и возвращает message."""
    response = client.chat.completions.create(
        model=os.getenv("OPENAI_MODEL", "qwen3.6-35b-a3b-ud-q4_k_m"),
        messages=messages,
        tools=TOOL_SCHEMA,
        tool_choice="required",
        parallel_tool_calls=False,
        max_tokens=16000,
    )
    return response.choices[0].message


def count_existing_fragments(folder: Path, basename: str) -> int:
    """Подсчитывает количество уже сохранённых фрагментов по файлам *-prompt-image.md."""
    max_number = 0
    pattern = re.compile(rf"^{re.escape(basename)}-(\d+)-prompt-image\.md$")

    for f in folder.iterdir():
        if not f.is_file() or f.suffix != ".md":
            continue
        m = pattern.match(f.name)
        if m:
            n = int(m.group(1))
            if n > max_number:
                max_number = n

    return max_number


def find_source_segments(segments: list, start: float, end: float) -> str:
    """Находит исходные сегменты по временному диапазону и возвращает их текст."""
    lines = []
    for seg in segments:
        seg_start = seg["start"]
        seg_end = seg["end"]
        # Сегмент пересекается с диапазоном сцены
        if seg_start < end and seg_end > start:
            text = seg["text"].strip().replace("\n", " ")
            lines.append(text)
    return " ".join(lines)


def find_last_round(folder: Path, basename: str) -> tuple[int | None, list]:
    """Находит последний файл {basename}-{N}-prompt-question-{try}.md и возвращает (round, messages)."""
    last_round = None
    last_messages = None
    pattern = re.compile(rf"^{re.escape(basename)}-(\d+)-prompt-question-(\d+)\.md$")

    for f in folder.iterdir():
        if not f.is_file() or f.suffix != ".md":
            continue
        m = pattern.match(f.name)
        if m:
            n = int(m.group(1))
            if last_round is None or n > last_round:
                last_round = n
                last_messages = json.loads(f.read_text(encoding="utf-8"))

    return last_round, last_messages


def write_fragment(folder, basename, number, data, segments):
    prefix = f"{basename}-{number:03d}"

    # Извлечь тайминг из описания
    img_match = TIMING_RE.search(data["inote"])
    if img_match:
        start_ts = img_match.group(1)
        end_ts = img_match.group(2)
        duration = float(img_match.group(3))
        time_line = f"  [{start_ts} - {end_ts}]"
    else:
        time_line = None
        start_ts = "00:00:00.000"
        end_ts = "00:00:00.000"
        duration = 0.0

    # Найти исходные сегменты по времени
    try:
        img_start = float(img_match.group(1).split(":")[0]) * 3600 if img_match else 0
        start_seconds, end_seconds = extract_timing(data["inote"])
        voice_text = find_source_segments(segments, start_seconds, end_seconds)
    except Exception:
        voice_text = ""

    # Формат тайминга для render.py: [HH:MM:SS.mmm - HH:MM:SS.mmm | X.XXX sec]
    time_header = f"{start_ts} - {end_ts} | {duration:.3f} sec"

    image_content = (
        "# Image fragment\n\n"
        f"## Time\n\n{time_header}\n\n"
        "## Voice\n\n"
        f"{voice_text.strip()}\n\n"
        "## Description\n\n"
        f"{data['inote'].strip()}\n\n"
        "## Prompt — Qwen Image 2.1 Turbo\n\n"
        f"{data['iprompt'].strip()}\n"
    )

    video_content = (
        "# Video fragment\n\n"
        f"## Time\n\n{time_header}\n\n"
        "## Voice\n\n"
        f"{voice_text.strip()}\n\n"
        "## Description\n\n"
        f"{data['vnote'].strip()}\n\n"
        "## Prompt — LTX-2.5\n\n"
        f"{data['vprompt'].strip()}\n"
    )

    image_path = folder / f"{prefix}-prompt-image.md"
    video_path = folder / f"{prefix}-prompt-video.md"

    image_path.write_text(image_content, encoding="utf-8")
    video_path.write_text(video_content, encoding="utf-8")

    print(f"[{number:03d}] {image_path.name}")
    print(f"[{number:03d}] {video_path.name}")
    if time_line:
        print(time_line)
    # Голосовой фрагмент
    voice_preview = voice_text.strip()
    if voice_preview:
        preview = voice_preview[:120].replace("\n", " ")
        if len(voice_preview) > 120:
            preview += "…"
        print(f"  Voice: {preview}")
    # Описание сцены (коротко)
    desc = data.get("vnote", "").strip()
    if desc:
        # Убираем тайминг из начала описания для читаемости
        desc_clean = TIMING_RE.sub("", desc).strip()
        preview_desc = desc_clean[:150].replace("\n", " ")
        if len(desc_clean) > 150:
            preview_desc += "…"
        print(f"  Scene: {preview_desc}")


def main():
    parser = argparse.ArgumentParser(
        description="Разбиение озвученного сценария на видеосцены."
    )

    parser.add_argument("input", type=Path)

    parser.add_argument(
        "--base-url",
        default=os.getenv("OPENAI_BASE_URL", "http://localhost:8080/v1"),
    )

    parser.add_argument(
        "--model",
        default=os.getenv("OPENAI_MODEL", "qwen3.6-35b-a3b-ud-q4_k_m"),
    )

    parser.add_argument(
        "--prompt",
        "-p",
        default=None,
        help="Имя .md файла в prompt/ для системного промпта. "
             "По умолчанию — первый по алфавиту.",
    )

    parser.add_argument(
        "--api-key",
        default=os.getenv("OPENAI_API_KEY", "EMPTY"),
    )

    parser.add_argument(
        "--max-rounds",
        type=int,
        default=200,
    )

    args = parser.parse_args()

    input_path = args.input.resolve()

    if not input_path.is_file():
        parser.error(f"Файл не найден: {input_path}")

    try:
        source_text_md = input_path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        parser.error(f"Ошибка чтения файла: {exc}")

    if not source_text_md:
        parser.error("Файл пуст.")

    segments = parse_voice_md(source_text_md)

    if not segments:
        parser.error("Не распознано ни одного сегмента в MD-файле. Ожидаемый формат: [ЧЧ:ММ:СС.мс - ЧЧ:ММ:СС.мс] текст")

    basename = get_basename(input_path)
    output_folder = input_path.parent

    # Максимальная граница — конец последнего сегмента
    last_segment_end = max(seg["end"] for seg in segments)

    client_args = {"api_key": args.api_key}

    if args.base_url:
        client_args["base_url"] = args.base_url

    client = OpenAI(**client_args)

    # Расширяем каждый сегмент вправо, чтобы включить паузу до следующего
    # (пауза между фрагментами идёт в конец предыдущего)
    for i, seg in enumerate(segments):
        if i < len(segments) - 1:
            next_start = segments[i + 1]["start"]
            if next_start > seg["end"]:
                seg["end"] = next_start

    source_text = segments_for_llm(segments)

    # Ищем, был ли прерванный запуск — восстанавливаем сессию
    last_round, saved_messages = find_last_round(output_folder, basename)

    if last_round is not None and saved_messages is not None:
        messages = saved_messages
        round_number = last_round + 1
        # Убедимся, что системный промпт соответствует выбранному файлу
        for msg in messages:
            if msg.get("role") == "system":
                msg["content"] = load_prompt(args.prompt)
                break
        print(f"Продолжение: найден промпт #{last_round}")
    else:
        prompt_text = load_prompt(args.prompt)
        messages = [
            {
                "role": "system",
                "content": prompt_text,
            },
            {
                "role": "user",
                "content": (
                    "Полностью обработай следующий файл озвучки. "
                    "Создай видеосцены через fragment. "
                    "Не пропускай ни одного участка речи.\n\n"
                    f"{source_text}"
                ),
            },
        ]
        round_number = 1

    # Подсчитываем уже сохранённые фрагменты (для правильного счётчика при возобновлении)
    existing_fragments = count_existing_fragments(output_folder, basename)
    fragments = []
    previous_end = None

    print(f"Input:  {input_path.name}")
    print(f"Output: {output_folder}")
    print(f"Model:  {args.model}")
    if existing_fragments > 0:
        print(f"Найдено уже сохранённых фрагментов: {existing_fragments}")
    print()

    for round_number in range(round_number, args.max_rounds + 1):
        # Если весь контент уже обработан — не запрашиваем новые сегменты
        if previous_end is not None and previous_end >= last_segment_end - 0.01:
            print(f"  Весь контент обработан (последний сегмент: {last_segment_end:.3f} сек)")
            break

        print(f"LLM request #{round_number}...")

        # Сохраняем промпт перед запросом (для возможности возобновления)
        try_num = 0
        next_fragment_number = existing_fragments + len(fragments) + 1
        save_attempt_question(output_folder, basename, next_fragment_number, try_num, messages)

        try:
            message = _llm_request(client, messages)
        except Exception as exc:
            print(f"\n  LLM API error (round {round_number}): {exc}")
            continue

        # Сохраняем ответ
        save_attempt_answer(output_folder, basename, next_fragment_number, try_num, message)

        messages.append(strip_reasoning(message.model_dump(exclude_none=True)))

        if not message.tool_calls:
            print(
                f"  No tool calls — обработка завершена "
                f"(всего фрагментов: {len(fragments)})"
            )
            break

        for tool_call in message.tool_calls:
            if tool_call.function.name != "fragment":
                print(
                    f"  Неожиданный tool: {tool_call.function.name} "
                    f"(id={tool_call.id}) — пропускаем"
                )
                messages.append({
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "content": json.dumps({
                        "success": False,
                        "error": f"Неожиданный tool: {tool_call.function.name}",
                    }, ensure_ascii=False),
                })
                continue

            data = json.loads(tool_call.function.arguments)

            # Повторная валидация до 5 раз
            last_error = None
            _error_type = None
            for attempt in range(1, 6):
                try:
                    start, end = validate_fragment(data, last_segment_end)

                    if previous_end is not None and start < previous_end - 0.002:
                        raise ValueError(
                            f"Пересечение фрагментов: {start:.3f} "
                            f"< {previous_end:.3f}"
                        )

                    break  # валидация прошла — выходим из цикла попыток
                except ValueError as val_err:
                    error_str = str(val_err)
                    # Если ошибка связана с концом контента — не перезапрашиваем
                    if "Всё содержимое уже обработано" in error_str:
                        last_error = val_err
                        _error_type = "end_of_content"
                        break  # выходим без перезапросов
                    last_error = val_err
                    _error_type = "validation"
                    if attempt < 5:
                        try_num += 1
                        # Сохраняем промпт с ошибкой валидации
                        retry_messages = messages + [{
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "content": json.dumps({
                                "success": False,
                                "error": str(val_err),
                            }, ensure_ascii=False),
                        }]
                        save_attempt_question(output_folder, basename, next_fragment_number, try_num, retry_messages)

                        print(
                            f"\n  ❌ Ошибка валидации (фрагмент #{next_fragment_number}, попытка #{attempt}):"
                        )
                        print(f"     {error_str}")
                        # Выводим данные фрагмента для отладки
                        data_preview = json.dumps(data, ensure_ascii=False, indent=4)[:600]
                        if len(json.dumps(data, ensure_ascii=False)) > 600:
                            data_preview += "\n     …"
                        print(f"     Данные:\n{data_preview}")
                        print()

                        print(
                            f"  → Перезапрос LLM (попытка #{try_num + 1})..."
                        )
                        # Перезапрашиваем ту же модель с текущим контекстом
                        try:
                            message = _llm_request(client, retry_messages)
                        except Exception as api_err:
                            print(f"  API error на перезапросе: {api_err}")
                            break
                        messages.append(strip_reasoning(message.model_dump(exclude_none=True)))

                        # Сохраняем ответ на перезапрос
                        save_attempt_answer(output_folder, basename, next_fragment_number, try_num, message)

                        if not message.tool_calls:
                            last_error = RuntimeError(
                                "Модель не вызвала fragment на перезапросе"
                            )
                            _error_type = "no_tool_call"
                            break

                        # Детальный вывод ответа
                        tc = message.tool_calls[0]
                        func_args = json.loads(tc.function.arguments)
                        print(f"  Ответ #{try_num} (id={tc.id[:8]}):")
                        for k, v in func_args.items():
                            preview = str(v)[:200].replace("\n", " ")
                            if len(str(v)) > 200:
                                preview += "…"
                            print(f"    {k}: {preview}")

                        # Берём первый tool_call из ответа
                        data = json.loads(tc.function.arguments)
                    else:
                        print(
                            f"\n  [!] Фрагмент (id={tool_call.id[:8]}): "
                            f"исчерпано 5 попыток. Последняя ошибка: {val_err}"
                        )

            # Если контент полностью обработан — завершаем работу
            if _error_type == "end_of_content":
                messages.append({
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "content": json.dumps({
                        "success": False,
                        "error": str(last_error),
                    }, ensure_ascii=False),
                })
                print(f"\n  [!] Контент полностью обработан. Последний сегмент: {last_segment_end:.3f} сек.")
                print(f"  Обработано фрагментов: {len(fragments)}")
                break

            # Остальные ошибки — пропускаем фрагмент, продолжаем цикл
            if last_error is not None:
                messages.append({
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "content": json.dumps({
                        "success": False,
                        "error": str(last_error),
                    }, ensure_ascii=False),
                })
                continue

            # Пауза между сегментами уже включена в предыдущий сегмент
            # (см. расширение сегментов выше)

            number = len(fragments) + 1

            write_fragment(
                output_folder,
                basename,
                number,
                data,
                segments,
            )

            fragments.append(data)
            previous_end = end

            messages.append({
                "role": "tool",
                "tool_call_id": tool_call.id,
                "content": json.dumps({
                    "success": True,
                    "fragment_number": number,
                    "saved": True,
                    "message": (
                        "Фрагмент сохранён. Продолжай со следующего "
                        "участка исходной озвучки. Не повторяй предыдущий."
                    ),
                }, ensure_ascii=False),
            })

    if len(fragments) == 0:
        raise RuntimeError("Не удалось создать ни одного фрагмента.")

    print(f"\nГотово! Сохранено фрагментов: {len(fragments)}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        sys.exit(130)
    except Exception as exc:
        print(f"\nERROR: {exc}", file=sys.stderr)
        sys.exit(1)
