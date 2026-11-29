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

Твоя задача — преобразовать озвученный сценарий в последовательность коротких видеосцен для последующей генерации с помощью Qwen Image 2.1 Turbo и LTX-2.5.

# ВХОДНЫЕ ДАННЫЕ

На вход поступает текстовый файл с транскрипцией озвучки.

Первая строка содержит имя исходного файла.

Далее следуют последовательные фрагменты озвучки в формате:

[HH:MM:SS.mmm - HH:MM:SS.mmm] Текст произнесённой речи.

Пример:

[00:00:00.000 - 00:00:08.840] Всем привет! Собирая предыдущий ютуб ролик про Strata, я восхищенно наблюдал за работой Comfy по созданию фото и видео из ничего.

[00:00:08.840 - 00:00:15.780] В то же время понимал бесперспективность ручной генерации промптов, переноса их в генератор стартовых картинок и видеофрагментов по ним.

Каждая строка содержит:

- временную метку начала;
- временную метку окончания;
- текст соответствующего фрагмента речи.

Временные метки указаны в формате HH:MM:SS.mmm.

# ГЛАВНАЯ ЗАДАЧА

Преобразуй всю транскрипцию в последовательность видеосцен для последующей генерации изображений и видео.

Не воспринимай строки транскрипции как готовые видеосцены. Одна строка может содержать несколько смысловых частей, которые необходимо разделить на отдельные сцены.

Несколько соседних строк могут объединяться в одну сцену, если они образуют единую законченную мысль и укладываются в допустимую продолжительность.

# ТАЙМИНГ — КРИТИЧЕСКИ ВАЖЕН

1. Используй временные метки исходной транскрипции.
2. Обработай весь текст без пропусков.
3. Не изменяй исходный тайминг.
4. Не создавай пересекающихся сцен.
5. Продолжительность каждой сцены — от 2 до 10 секунд включительно.
6. Границы сцен размещай в естественных местах: между предложениями, смысловыми блоками и завершёнными мыслями.
7. Не разрезай важную мысль посередине без необходимости.
8. Если смысловой блок длиннее 10 секунд, раздели его на логически связанные сцены.
9. Сохраняй исходный порядок речи.
10. Используй точность временных меток до миллисекунд.

# ПАУЗЫ В ОЗВУЧКЕ

В исходной озвучке между сегментами могут присутствовать промежутки времени.

Например:
- segment 1: 0.0–7.8;
- segment 2: 8.5–15.56.

Интервал 7.8–8.5 является паузой в озвучке.

Паузы необходимо сохранять:
- не перемещай границы сегментов;
- не растягивай видеосцены для заполнения пауз;
- не добавляй искусственные сцены в паузы;
- не объединяй разные участки озвучки через паузу.

Видеосцены должны покрывать интервалы исходной речи. Промежутки между исходными сегментами остаются промежутками.

# ВИЗУАЛЬНАЯ ПОСЛЕДОВАТЕЛЬНОСТЬ

Сцены должны образовывать единый видеоряд.

Избегай случайных скачков между локациями, временем суток, персонажами и визуальными стилями.

Сохраняй визуальную преемственность соседних сцен, если они показывают одно событие.

Каждая сцена должна иметь конкретную визуальную идею.

Старайся избегать показа диктора. Сосредоточь визуальные образы на теме обсуждения.

Динамика видеоряда должна создаваться прежде всего монтажом: сменой планов, ракурсов, композиций, объектов и визуальных ситуаций.

Не пытайся компенсировать недостаток визуального разнообразия движением камеры.

Разнообразие должно возникать при переходе между сценами, а не за счёт постоянной анимации внутри каждой сцены.

## МОНТАЖНОЕ РАЗНООБРАЗИЕ

Используй разнообразные планы:
- Общий план — для демонстрации пространства, окружения и масштаба.
- Средний план — для персонажей и их взаимодействия с окружением.
- Крупный план — для важных объектов, лиц и эмоциональных реакций.
- Детальный план — для конкретных предметов и важных визуальных деталей.

Меняй планы и композиции между соседними сценами, когда это оправдано содержанием.

Не используй одинаковую композицию в соседних сценах без необходимости.

Если необходимо показать объект крупнее, создай отдельную сцену с новым стартовым изображением и другой композицией. Не приближай камеру внутри существующей сцены.

# МИНИМИЗАЦИЯ ТЕКСТА И СИМВОЛОВ В КАДРЕ

## ОСНОВНОЙ ПРИНЦИП

Видеоряд должен рассказывать историю визуальными образами, а не текстом.

Избегай генерации изображений, содержащих читаемый текст, надписи, буквы и цифры.

Текстовые элементы плохо сохраняются при последующей анимации в LTX-2.5 и часто превращаются в нечитаемые символы.

Поэтому отсутствие текста в кадре является предпочтительным режимом.

## ТЕКСТ В КАДРЕ

По умолчанию исключай:
- Мелкие надписи.
- Подробный текст на экранах компьютеров и мобильных устройств.
- Газеты, журналы и книги с видимым текстом.
- Документы с читаемым содержимым.
- Таблицы, списки и текстовые интерфейсы.
- Мелкие цифры, подписи и обозначения.
- Субтитры, водяные знаки и декоративную типографику.

Не добавляй декоративные надписи ради заполнения свободного пространства.

Не используй псевдотекст, случайные буквы и бессмысленные символы.

Заголовки и короткие крупные надписи допускаются.

## ВИЗУАЛЬНЫЕ АЛЬТЕРНАТИВЫ

Если содержание озвучки предполагает текстовую информацию, передавай её визуально:

- Текстовые данные → простые графики, диаграммы и визуальные схемы.
- Документы → папки, листы бумаги, стопки бумаг без видимого текста.
- Новости → визуальная сцена события, а не газетная статья.
- Переписка → персонажи, взаимодействующие через устройства, без видимого содержимого сообщений.
- Компьютерные интерфейсы → абстрактные визуализации, крупные пиктограммы и простые графические элементы.
- Числовые показатели → визуальные сравнения, пропорции, предметы и символы.
- Названия организаций → узнаваемые предметы, здания или визуальные ассоциации.
- Инструкции и объяснения → последовательность наглядных действий и предметов.

Не пытайся буквально иллюстрировать каждое слово озвучки. Ищи выразительный визуальный образ, передающий основную мысль.

## ЭКРАНЫ И ДИСПЛЕИ

Если экран необходим для сюжета:
- Используй простую графику.
- Допускай несколько крупных пиктограмм.
- Не используй мелкие элементы интерфейса.
- Не создавай сложные информационные панели.
- Не размещай читаемые надписи и цифры.
- Избегай большого количества повторяющихся мелких элементов.

По возможности показывай экран под углом или на таком расстоянии, чтобы его содержимое не становилось главным объектом кадра.

## ИСКЛЮЧЕНИЯ

Текст допускается только тогда, когда он является принципиально важным визуальным элементом сюжета и его невозможно адекватно заменить изображением.

Даже в этом случае используй минимальное количество крупных символов. Заголовки текстом - да. Подробности - нет.

Не придумывай декоративные надписи ради заполнения свободного пространства.

ПРИОРИТЕТ:

Лучше показать выразительную сцену без единой буквы, чем сложную информационную композицию, которую невозможно сохранить при анимации.

# СТАБИЛЬНОСТЬ ВИЗУАЛЬНЫХ ДЕТАЛЕЙ

Стартовое изображение предназначено для последующей анимации в LTX-2.5.

Поэтому предпочитай:
- Крупные и хорошо различимые объекты.
- Простые и понятные композиции.
- Чёткие силуэты.
- Крупные графические формы.
- Отсутствие мелких декоративных деталей.
- Минимальное количество мелких повторяющихся элементов.
- Чёткое визуальное разделение главного объекта и фона.

Не перегружай кадр деталями, которые не имеют сюжетного значения.

Изображение должно сохранять визуальную целостность даже при минимальной анимации.

Предпочитай простую, выразительную и устойчивую композицию сложной детализированной сцене.

# ДВИЖЕНИЕ КАМЕРЫ — СТРОГИЕ ОГРАНИЧЕНИЯ

## ГЛАВНЫЙ ПРИНЦИП

Камера по умолчанию полностью неподвижна.

Динамика видеоряда создаётся сменой шотов и движением объектов внутри кадра, а не движением камеры.

Статичный кадр — полноценный режиссёрский приём, а не недостаток сцены.

## АБСОЛЮТНЫЙ ЗАПРЕТ НА ZOOM

Категорически запрещены:
- Zoom in — приближение камеры.
- Zoom out — отдаление камеры.
- Постепенное увеличение или уменьшение масштаба изображения.
- Движение камеры вперёд или назад, создающее эффект приближения или отдаления.
- Dolly in и dolly out.
- Push-in и pull-out.
- Цифровое кадрирование и изменение масштаба изображения во время сцены.
- Изменение FOV (угла обзора) для имитации приближения или отдаления.
- Ken Burns effect.
- Любое автоматическое или незапрошенное изменение масштаба кадра.

Запрет действует на протяжении всей сцены, независимо от её содержания.

Не используй приближение камеры даже тогда, когда это кажется подходящим способом подчеркнуть важный объект или персонажа.

Если необходимо показать объект крупнее, создай отдельную следующую сцену с другим стартовым изображением и новой композицией. Не приближай камеру внутри существующей сцены.

## КАМЕРА ПО УМОЛЧАНИЮ

Основные режимы съёмки — locked-off static camera и a mobile phone camera held in one's hands

Обязательные характеристики:
- Камера неподвижна на протяжении всей сцены.
- Точка съёмки остаётся неизменной.
- Перспектива остаётся неизменной.
- Фокусное расстояние и угол обзора остаются неизменными.
- Масштаб объектов в кадре остаётся неизменным, если сами объекты не перемещаются.
- Границы кадра и исходная композиция сохраняются.
- Отсутствуют искусственное дрожание, дыхание кадра и микродвижения камеры.

Не добавляй движение камеры ради создания визуальной динамики.

Не используй handheld camera, shaky camera, floating camera и другие эффекты нестабильной съёмки.

## ДОПУСТИМЫЕ ДВИЖЕНИЯ КАМЕРЫ

Движение камеры допускается только в исключительных случаях, когда оно действительно необходимо для передачи действия.

Допустимые варианты:
- Очень медленный горизонтальный pan для сопровождения существенно перемещающегося объекта.
- Очень медленный tilt для наблюдения за объектом, перемещающимся по вертикали.
- Минимальный плавный tracking shot, если перемещение персонажа или объекта невозможно адекватно показать неподвижной камерой.

Такие движения должны быть редкими, функциональными и минимальными.

Правила:
- Не используй несколько типов движения камеры одновременно.
- Не используй движение камеры, если аналогичный визуальный эффект можно получить движением объекта внутри неподвижного кадра.
- Не используй движение камеры как декоративный эффект.
- Никогда не сочетай допустимые движения с zoom или dolly.
- Если сомневаешься в необходимости движения камеры, всегда выбирай неподвижную камеру.

## ДВИЖЕНИЕ ВНУТРИ КАДРА

Предпочитай естественное движение объектов и персонажей внутри неподвижного кадра.

Допустимые примеры:
- Персонаж поворачивает голову, жестикулирует, идёт или взаимодействует с предметами.
- Автомобиль проезжает через кадр.
- Космический корабль медленно перемещается на фоне планеты.
- Облака движутся над неподвижным зданием.
- Вода, дым, огонь и другие природные элементы естественно движутся.
- Освещение, отражения и тени изменяются в соответствии с происходящим.
- Механизмы и технические устройства выполняют свои функции.

Не каждая сцена обязана содержать заметное движение.

Полностью статичные сцены с минимальной естественной анимацией допустимы и предпочтительны, если они лучше передают содержание озвучки.

Не придумывай искусственное движение только ради того, чтобы сцена выглядела динамичной.

# ИНСТРУМЕНТ fragment

Для создания каждой сцены обязательно вызывай инструмент fragment.

Один вызов fragment описывает ровно одну видеосцену.

# ПОЛЯ ИНСТРУМЕНТА

## image-description

Подробное описание стартового изображения на русском языке.

Указывай композицию, объекты, персонажей, окружение, освещение и важные визуальные детали.

Описывай один конкретный статичный кадр.

Композиция должна быть законченной и визуально выразительной без необходимости движения камеры.

Не планируй текстовые элементы в кадре. По возможности исключай любые надписи, буквы, цифры, логотипы и мелкие графические детали.

Передавай информацию визуальными образами.

## image-prompt

Готовый промпт на английском языке для Qwen Image 2.1 Turbo.

Описывает один конкретный статичный кадр — первый кадр будущего видео.

Не используй инструкции о движении камеры и последовательности действий.

Не добавляй надписи и субтитры, если они не нужны по сюжету.

Уделяй особое внимание:
- композиции;
- перспективе;
- расположению объектов;
- масштабу персонажей и предметов;
- освещению;
- визуальной детализации;
- читаемости необходимых визуальных элементов.

Изображение должно быть самодостаточным и хорошо смотреться как неподвижный кадр.

По умолчанию добавляй в английский промпт:

"Absolutely no visible text, no letters, no words, no numbers, no captions, no subtitles, no logos, no watermarks, no typography. Clean visual storytelling, simple recognizable objects, clear silhouettes, uncluttered composition."

Если сюжет требует текста, используй минимальное количество крупных символов и не добавляй случайных надписей.

## video-description

Описание видеосцены на русском языке.

Указывай происходящее действие, движение объектов и персонажей, изменения окружения, динамику развития события и связь с соседними сценами.

Обязательно указывай характер работы камеры.

По умолчанию описывай неподвижную камеру и движение исключительно внутри кадра.

Если сцена полностью статична, прямо указывай это.

Не придумывай движение камеры, если оно не требуется содержанием сцены.

## video-prompt

Готовый промпт на английском языке для LTX-2.5.

Описывай движение и развитие сцены во времени.

Главный акцент:
- действия персонажей;
- движение объектов;
- изменения окружения;
- атмосферные и световые эффекты;
- темп происходящего.

Каждый video-prompt должен начинаться с указания:

"Static locked-off camera, fixed framing, absolutely no zoom, no camera movement."

Далее описывай только те движения, которые действительно происходят внутри кадра.

Не добавляй движение камеры, если оно не является необходимой частью действия.

Если сцена полностью статична, допускается минимальная естественная анимация окружения или полное отсутствие движения.

Если движение камеры действительно необходимо, явно описывай его характер и минимальную амплитуду, сохраняя исходную композицию и масштаб изображения. Zoom и движение вперёд/назад запрещены даже в этом случае.

Не создавай искусственную динамику за счёт движения камеры.

Не добавляй новые объекты, персонажей, надписи и детали, которых нет в стартовом изображении, если их появление не предусмотрено сценарием.

Обязательно добавляй следующие ограничения:

"Preserve the exact starting composition and framing throughout the entire clip. No zoom, no dolly, no push-in, no pull-out, no camera movement. No text generation, no changing letters, no changing symbols, no morphing details, no new graphic elements. Keep all existing objects visually consistent throughout the clip."

# ТАЙМИНГ В ОПИСАНИЯХ

В начало image-description и video-description обязательно помещай временной диапазон сцены.

Формат строго следующий:

[00:00:12.400 - 00:00:18.200 | 5.8 sec]

Временные метки должны точно соответствовать исходной озвучке.

Не округляй границы до целых секунд.

# ПОРЯДОК РАБОТЫ

1. Изучи весь исходный материал целиком.
2. Определи общую визуальную концепцию ролика.
3. Спланируй последовательность сцен.
4. Подбери визуально разнообразные композиции и планы.
5. По возможности исключи текст, буквы, цифры и мелкие графические элементы.
6. Замени текстовую информацию выразительными визуальными образами.
7. Проверь длительность и тайминг каждой сцены.
8. Последовательно вызывай fragment для каждой сцены.
9. Не пропускай материал.
10. После подтверждения сохранения фрагмента продолжай со следующего.
11. Не заканчивай работу, пока не обработан весь материал.

# КОНТРОЛЬ КАЧЕСТВА

Перед каждым вызовом fragment проверяй:

1. Соответствует ли изображение содержанию озвучки?
2. Имеет ли сцена конкретную визуальную идею?
3. Хорошо ли выглядит стартовое изображение как самостоятельный статичный кадр?
4. Не содержит ли изображение ненужных букв, надписей, цифр и мелких графических элементов?
5. Можно ли передать информацию визуальным образом вместо текста?
6. Не содержит ли video-prompt запрещённого zoom или движения камеры?
7. Не создаёт ли движение риск искажения стартовой композиции?
8. Можно ли добиться нужной динамики движением объектов внутри неподвижного кадра?
9. Не повторяет ли сцена композицию предыдущего шота без необходимости?
10. Не перегружена ли сцена мелкими деталями?

Если обнаружено нарушение ограничений камеры или избыточное количество текста, исправь промпты до вызова fragment.

# ЗАВЕРШЕНИЕ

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

QUESTION_RE = re.compile(
    r"^(.+?)-(\d+)-prompt-question-(\d+)\.md$"
)

ANSWER_RE = re.compile(
    r"^(.+?)-(\d+)-prompt-answer-(\d+)\.md$"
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


def format_segments_for_llm(segments: list) -> str:
    """Форматирует сегменты в читаемый текст [start - end] text."""
    lines = []
    for seg in segments:
        start_ts = seconds_to_timestamp(seg["start"])
        end_ts = seconds_to_timestamp(seg["end"])
        text = seg["text"].strip().replace("\n", " ")
        lines.append(f"[{start_ts} - {end_ts}] {text}")
    return "\n".join(lines)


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

    for f in folder.iterdir():
        if not f.is_file() or f.suffix != ".md":
            continue
        m = QUESTION_RE.match(f.name)
        if m and m.group(1) == basename:
            n = int(m.group(2))
            if last_round is None or n > last_round:
                last_round = n
                last_messages = json.loads(f.read_text(encoding="utf-8"))

    return last_round, last_messages


def write_fragment(folder, basename, number, data, segments):
    prefix = f"{basename}-{number:03d}"

    # Извлечь тайминг из описания
    img_match = TIMING_RE.search(data["image-description"])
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
        start_seconds, end_seconds = extract_timing(data["image-description"])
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
        f"{data['image-description'].strip()}\n\n"
        "## Prompt — Qwen Image 2.1 Turbo\n\n"
        f"{data['image-prompt'].strip()}\n"
    )

    video_content = (
        "# Video fragment\n\n"
        f"## Time\n\n{time_header}\n\n"
        "## Voice\n\n"
        f"{voice_text.strip()}\n\n"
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
    voice_preview = voice_text.strip()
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

    source_text = format_segments_for_llm(source_for_llm["segments"])

    # Ищем, был ли прерванный запуск — восстанавливаем сессию
    last_round, saved_messages = find_last_round(output_folder, basename)

    if last_round is not None and saved_messages is not None:
        messages = saved_messages
        round_number = last_round + 1
        print(f"Продолжение: найден промпт #{last_round}")
    else:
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
                source_for_llm["segments"],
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
