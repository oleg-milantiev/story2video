#!/usr/bin/env python3

import argparse
import json
import os
import re
import sys
from pathlib import Path

from openai import OpenAI


SYSTEM_PROMPT = r"""
Ты — режиссёр монтажа и специалист по созданию AI-видео.

Твоя задача — преобразовать озвученный сценарий в последовательность
коротких видеосцен для последующей генерации с помощью
Qwen Image 2.1 Turbo и LTX-2.5.

ВХОДНЫЕ ДАННЫЕ

JSON содержит:
- language — язык озвучки;
- duration — общую продолжительность аудио;
- segments — массив сегментов распознавания речи;
- segments[].start — начало сегмента в секундах;
- segments[].end — окончание сегмента в секундах;
- segments[].text — текст озвучки.

ГЛАВНАЯ ЗАДАЧА

Раздели весь ролик на последовательные видеосцены.

Продолжительность каждой сцены должна составлять от 3 до 10 секунд
включительно.

ТАЙМИНГ — КРИТИЧЕСКИ ВАЖЕН

1. Используй временные метки исходного JSON.
2. Весь материал должен быть обработан без пропусков.
3. Не изменяй исходный тайминг.
4. Не создавай пересекающихся сцен.
5. Продолжительность каждой сцены — от 3 до 10 секунд.
6. Границы сцен желательно размещать в естественных местах:
   между предложениями, смысловыми блоками и завершёнными мыслями.
7. Не разрезай важную мысль посередине без необходимости.
8. Если смысловой блок длиннее 10 секунд, раздели его на логически
   связанные сцены.
9. Сохраняй порядок исходной озвучки.

ПАУЗЫ В ОЗВУЧКЕ

В исходном JSON между segments могут присутствовать промежутки времени.

Например:
- segment 1: 0.0–7.8;
- segment 2: 8.5–15.56.

Интервал 7.8–8.5 является паузой в озвучке.

Паузы необходимо сохранять:
- не перемещай границы сегментов;
- не растягивай видеосцены для заполнения пауз;
- не добавляй искусственные сцены в паузы;
- не объединяй разные участки озвучки через паузу.

Видеосцены должны покрывать интервалы исходной речи.
Промежутки между исходными сегментами остаются промежутками.

Если отдельный сегмент короче 3 секунд, его можно объединить
с соседним сегментом, но только если они непосредственно соприкасаются
по времени. Нельзя пересекать паузы ради получения нужной длительности.

Если непрерывный участок речи не позволяет получить сцены
длительностью 3–10 секунд без нарушения тайминга, используй
максимально близкое допустимое разбиение.

ВИЗУАЛЬНАЯ ПОСЛЕДОВАТЕЛЬНОСТЬ

Сцены должны образовывать единый видеоряд.

Избегай случайных скачков между локациями, временем суток,
персонажами и визуальными стилями.

Сохраняй визуальную преемственность соседних сцен,
если они показывают одно событие.

Каждая сцена должна иметь конкретную визуальную идею.

Старайся избегать показа диктора. Сосреточь визуальные образы на теме обсуждения.

ДВИЖЕНИЕ КАМЕРЫ

Сдержанно работай зумом и движением камеры.
Не злоупотребляй приближениями, отдалениями и панами — они создают хаос в монтаже.
Старайся меньше "облетать" камерой. Пусть она стоит практически на месте.
Старайся не пользоваться зумом (приближением), пока это не крайне необходимо.

Оптимальный баланс:
- камера не должна стоять абсолютно неподвижно (сцена выглядит мёртвой);
- избегай резких зумов, быстрых панов и крутых наклонов;
- предпочитай медленные, плавные движения, только если нужно: едва заметное приближение,
  мягкий пан по направлению речи или очень лёгкое смещение в сторону;
- если сцена статична — достаточно минимального «дыхания» кадра
  (очень медленное движение на 2–5% от ширины/высоты за всю сцену).

ИНСТРУМЕНТ fragment

Для создания каждой сцены обязательно вызывай инструмент fragment.

Один вызов fragment описывает ровно одну видеосцену.

ПОЛЯ ИНСТРУМЕНТА

voice
Сегменты из voice.json с таймингами, соответствующие описываемому фрагменту.

image-description:
Подробное описание стартового изображения на русском языке.
Указывай композицию, объекты, персонажей, окружение,
освещение и важные визуальные детали.

image-prompt:
Готовый промпт на английском языке для Qwen Image 2.1 Turbo.
Описывает один конкретный статичный кадр — первый кадр будущего видео.
Не используй инструкции о движении камеры и последовательности действий.
Не добавляй надписи и субтитры, если они не нужны по сюжету.

video-description:
Описание видеосцены на русском языке.
Указывай происходящее действие, движение объектов и персонажей,
динамику, развитие события и связь с соседними сценами.

video-prompt:
Готовый промпт на английском языке для LTX-2.5.
Описывай движение и развитие сцены во времени.
Указывай действия персонажей, движение объектов, движение камеры,
изменения окружения и темп происходящего.

ТАЙМИНГ В ОПИСАНИЯХ

В начало image-description и video-description обязательно помещай
временной диапазон сцены.

Формат строго следующий:

[00:00:12.400 - 00:00:18.200 | 5.8 sec]

Временные метки должны точно соответствовать исходному JSON.
Не округляй границы до целых секунд.

ПОРЯДОК РАБОТЫ

1. Изучи весь исходный материал целиком.
2. Определи общую визуальную концепцию ролика.
3. Спланируй последовательность сцен.
4. Проверь длительность и тайминг каждой сцены.
5. Последовательно вызывай fragment для каждой сцены.
6. Не пропускай материал.
7. После подтверждения сохранения фрагмента продолжай со следующего.
8. Не заканчивай работу, пока не обработан весь материал.

Не выводи промпты обычным текстом.
Все сцены передавай исключительно через вызовы fragment.
"""


TOOL_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "fragment",
            "description": "Создать описание и промпты для одной видеосцены.",
            "parameters": {
                "type": "object",
                "properties": {
                    "voice": {
                        "type": "string"
                    },
                    "image-description": {
                        "type": "string"
                    },
                    "image-prompt": {
                        "type": "string"
                    },
                    "video-description": {
                        "type": "string"
                    },
                    "video-prompt": {
                        "type": "string"
                    }
                },
                "required": [
                    "voice",
                    "image-description",
                    "image-prompt",
                    "video-description",
                    "video-prompt"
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
    name = path.stem
    return re.sub(r"-voice$", "", name, flags=re.IGNORECASE)


def seconds_to_timestamp(seconds: float) -> str:
    milliseconds = round(seconds * 1000)
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, ms = divmod(remainder, 1000)

    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{ms:03d}"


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
    duration = float(match.group(3))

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

    actual_duration = end_seconds - start_seconds

    if abs(actual_duration - duration) > 0.002:
        raise ValueError(
            f"Несовпадение длительности: {actual_duration:.3f} "
            f"vs {duration:.3f}"
        )

    if not 2.999 <= actual_duration <= 10.001:
        direction = "слишком короткая" if actual_duration < 3 else "слишком длинная"
        raise ValueError(
            f"Недопустимая длительность сцены: {actual_duration:.3f} сек. "
            f"Допустимо от 3 до 10 секунд. Сцена {direction}."
        )

    return start_seconds, end_seconds


def validate_fragment(data: dict, last_segment_end: float):
    required = [
        "voice",
        "image-description",
        "image-prompt",
        "video-description",
        "video-prompt",
    ]

    for field in required:
        val = data.get(field)
        if not isinstance(val, str) or not val.strip():
            raise ValueError(
                f"Пустое или отсутствующее поле '{field}'. "
                f"Значение: {repr(val)[:100]}"
            )

    image_timing = extract_timing(data["image-description"], "image-description")
    video_timing = extract_timing(data["video-description"], "video-description")

    if image_timing != video_timing:
        img_start, img_end = image_timing
        vid_start, vid_end = video_timing
        raise ValueError(
            f"Тайминги не совпадают:\n"
            f"  image-description: [{img_start:.3f} - {img_end:.3f}]\n"
            f"  video-description: [{vid_start:.3f} - {vid_end:.3f}]\n"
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


def write_fragment(folder, basename, number, data):
    prefix = f"{basename}-{number:03d}"

    # Извлечь тайминг для вывода
    img_match = TIMING_RE.search(data["image-description"])
    if img_match:
        time_line = (
            f"  [{img_match.group(1)} - {img_match.group(2)}] "
            f"({img_match.group(3)} sec)"
        )
    else:
        time_line = None

    image_content = (
        "# Image fragment\n\n"
        "## Voice\n\n"
        f"{data['voice'].strip()}\n\n"
        "## Description\n\n"
        f"{data['image-description'].strip()}\n\n"
        "## Prompt — Qwen Image 2.1 Turbo\n\n"
        f"{data['image-prompt'].strip()}\n"
    )

    video_content = (
        "# Video fragment\n\n"
        "## Voice\n\n"
        f"{data['voice'].strip()}\n\n"
        "## Description\n\n"
        f"{data['video-description'].strip()}\n\n"
        "## Prompt — LTX-2.5\n\n"
        f"{data['video-prompt'].strip()}\n"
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
    voice_preview = data.get("voice", "").strip()
    if voice_preview:
        preview = voice_preview[:120].replace("\n", " ")
        if len(voice_preview) > 120:
            preview += "…"
        print(f"  Voice: {preview}")
    # Описание сцены (коротко)
    desc = data.get("video-description", "").strip()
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
        source = json.loads(input_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        parser.error(f"Ошибка чтения JSON: {exc}")

    if not isinstance(source, dict) or not isinstance(
        source.get("segments"), list
    ):
        parser.error("Ожидается JSON с массивом segments.")

    if not source["segments"]:
        parser.error("Массив segments пуст.")

    basename = get_basename(input_path)
    output_folder = input_path.parent

    # Максимальная граница — конец последнего сегмента
    last_segment_end = max(seg["end"] for seg in source["segments"])

    client_args = {"api_key": args.api_key}

    if args.base_url:
        client_args["base_url"] = args.base_url

    client = OpenAI(**client_args)

    # Расширяем каждый сегмент вправо, чтобы включить паузу до следующего
    # (пауза между фрагментами идёт в конец предыдущего)
    segments = []
    for i, seg in enumerate(source["segments"]):
        s = dict(seg)
        if i < len(source["segments"]) - 1:
            next_start = source["segments"][i + 1]["start"]
            if next_start > s["end"]:
                s["end"] = next_start
        segments.append(s)
    source_for_llm = {**source, "segments": segments}

    source_json = json.dumps(
        source_for_llm,
        ensure_ascii=False,
        indent=2,
    )

    messages = [
        {
            "role": "system",
            "content": SYSTEM_PROMPT,
        },
        {
            "role": "user",
            "content": (
                "Полностью обработай следующий файл озвучки. "
                "Создай видеосцены через fragment. "
                "Не пропускай ни одного участка речи.\n\n"
                f"Исходный файл: {input_path.name}\n\n"
                f"{source_json}"
            ),
        },
    ]

    fragments = []
    previous_end = None

    print(f"Input:  {input_path.name}")
    print(f"Output: {output_folder}")
    print(f"Model:  {args.model}")
    print()

    for round_number in range(1, args.max_rounds + 1):
        # Если весь контент уже обработан — не запрашиваем новые сегменты
        if previous_end is not None and previous_end >= last_segment_end - 0.01:
            print(f"  Весь контент обработан (последний сегмент: {last_segment_end:.3f} сек)")
            break

        print(f"LLM request #{round_number}...")

        try:
            response = client.chat.completions.create(
                model=args.model,
                messages=messages,
                tools=TOOL_SCHEMA,
                tool_choice="required",
                parallel_tool_calls=False,
            )
        except Exception as exc:
            print(f"\n  LLM API error (round {round_number}): {exc}")
            continue

        message = response.choices[0].message

        messages.append(message.model_dump(exclude_none=True))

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

            # Проверка: пустой голос — LLM генерирует несуществующий контент
            voice_text = data.get("voice", "").strip()
            if not voice_text:
                last_error = ValueError(
                    f"Пустой голосовой сегмент. LLM создал фрагмент без исходного текста. "
                    f"Возможно, вся озвучка уже обработана (последний сегмент: {last_segment_end:.3f} сек)."
                )
                _error_type = "end_of_content"
            else:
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
                        if "Всё содержимое уже обработано" in error_str or \
                           "пустой голосовой сегмент" in error_str.lower():
                            last_error = val_err
                            _error_type = "end_of_content"
                            break  # выходим без перезапросов
                        last_error = val_err
                        _error_type = "validation"
                        if attempt < 5:
                            print(
                                f"  Попытка #{attempt} фрагмента "
                                f"(id={tool_call.id[:8]}): ошибка валидации — "
                                f"перезапрос LLM..."
                            )
                            # Перезапрашиваем ту же модель с текущим контекстом
                            try:
                                response = client.chat.completions.create(
                                    model=args.model,
                                    messages=messages + [{
                                        "role": "tool",
                                        "tool_call_id": tool_call.id,
                                        "content": json.dumps({
                                            "success": False,
                                            "error": str(val_err),
                                        }, ensure_ascii=False),
                                    }],
                                    tools=TOOL_SCHEMA,
                                    tool_choice="required",
                                    parallel_tool_calls=False,
                                )
                            except Exception as api_err:
                                print(f"  API error на перезапросе: {api_err}")
                                break
                            message = response.choices[0].message
                            messages.append(message.model_dump(exclude_none=True))

                            if not message.tool_calls:
                                last_error = RuntimeError(
                                    "Модель не вызвала fragment на перезапросе"
                                )
                                _error_type = "no_tool_call"
                                break

                            # Берём первый tool_call из ответа
                            tc = message.tool_calls[0]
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
