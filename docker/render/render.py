#!/usr/bin/env python3

import argparse
import html
import json
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

# Ensure project root is on sys.path for the comfy package.
_PKG = Path(__file__).resolve().parent
if str(_PKG) not in sys.path:
    sys.path.insert(0, str(_PKG))

from comfy import (
    ComfyClient,
    QwenT2IAdapter,
    QwenEditAdapter,
    LTXI2VAdapter,
    PikaH3Ref2VAAdapter,
    ComfyError,
)

# Имена файлов:
# {basename}-{num}-prompt-image.md
# {basename}-{num}-prompt-video.md
# {basename}-character-{N}.md  (описание персонажа)
# {basename}-character-{N}.png / -close.png  (результат режима character)
# {basename}-{num}-edit.png  (результат режима edit; режим video
#                             использует его как первый кадр, если есть)

FILE_RE = re.compile(
    r"^(?P<basename>.+)-(?P<num>\d{3})-prompt-(?P<mode>image|video)\.md$"
)

# Файл описания персонажа: {basename}-character-{N}.md
CHARACTER_FILE_RE = re.compile(
    r"^(?P<basename>.+)-character-(?P<num>\d+)\.md$"
)

# Ракурсы персонажа, генерируемые через Qwen Image Edit поверх
# исходного кадра {basename}-character-{N}.png. Ключ — суффикс файла,
# значение — инструкция редактирования (английский промпт).
CHARACTER_VIEWS = {
    "side": (
        "Rotate the camera around the character to a side view profile "
        "(full body, 90 degrees to the left). Keep the character's face, "
        "hair, outfit, colors, proportions and every accessory exactly "
        "the same as in <image_1>. Same plain neutral background, same "
        "even soft uniform lighting, same camera distance and full-body "
        "framing. Do not change the character design."
    ),
    "back": (
        "Rotate the camera around the character to a full back view "
        "(full body, seen from behind). Keep the character's hair, "
        "outfit, colors, proportions and every accessory exactly the "
        "same as in <image_1>, showing the back of the head, clothes "
        "and shoes. Same plain neutral background, same even soft "
        "uniform lighting, same camera distance and full-body framing. "
        "Do not change the character design."
    ),
}

# LTX генерирует видео чуть короче запрошенной длительности, поэтому
# всегда запрашиваем с запасом. Излишек подрезается на этапе draft
# по таймингам таймлайна (_draft).
DURATION_MARGIN = 0.25

# Движок генерации видео: LTX i2v (по умолчанию) или Pika H3 (ref2va).
VIDEO_ENGINES = ("ltx", "pika")

# Частота кадров для idraft (слайдшоу из статичных изображений).
IDRAFT_FPS = 25

# Дополнение к видео-промпту для Pika H3: статическая часть о том,
# что кадр — первый; аудио-часть добавляется динамически, если
# сегментный wav найден на диске.
PIKA_PROMPT_FIRST_FRAME = (
    "The provided image is the first frame of this shot: the video must "
    "begin exactly from this frame and continue its motion naturally."
)
PIKA_PROMPT_AUDIO = (
    " The provided audio clip is a segment of the soundtrack for this "
    "part of the music video: use it as an audio reference and match the "
    "rhythm, energy and mood of the scene to the music, letting the pace "
    "of movement and the dynamics of the shot follow it."
)


def build_pika_prompt(prompt: str, has_audio: bool) -> str:
    """Видео-промпт + инструкция Pika о первом кадре и аудио-референсе."""
    suffix = PIKA_PROMPT_FIRST_FRAME
    if has_audio:
        suffix += PIKA_PROMPT_AUDIO
    return f"{prompt}\n\n{suffix}"


def read_prompt(path: Path, mode: str) -> str:
    """Извлекает английский промпт из Markdown-файла."""

    content = path.read_text(encoding="utf-8")

    if mode == "image":
        heading = r"## Prompt\s*[—-]\s*Qwen Image 2\.1 Turbo"
    else:
        heading = r"## Prompt\s*[—-]\s*LTX-2\.5"

    match = re.search(
        heading + r"\s*\n(.*?)(?=\n## |\Z)",
        content,
        re.DOTALL | re.IGNORECASE,
    )

    if not match:
        raise ValueError(
            f"Не найден раздел с промптом в {path.name}"
        )

    prompt = match.group(1).strip()

    if not prompt:
        raise ValueError(f"Пустой промпт в {path.name}")

    return prompt


def discover_fragments(folder: Path, mode: str):
    """Находит все фрагменты и группирует их по basename."""

    fragments = {}

    for path in folder.glob("*.md"):
        match = FILE_RE.match(path.name)

        if not match:
            continue

        if match.group("mode") != mode:
            continue

        basename = match.group("basename")
        number = int(match.group("num"))

        fragments.setdefault(basename, {})[number] = path

    if not fragments:
        raise RuntimeError(
            f"Не найдены MD-файлы для режима {mode} в {folder}"
        )

    if len(fragments) > 1:
        names = ", ".join(sorted(fragments))
        raise RuntimeError(
            f"В папке обнаружено несколько basename: {names}. "
            "Используй отдельную папку для каждого ролика."
        )

    basename = next(iter(fragments))
    return basename, fragments[basename]


def _draft(folder: Path, basename: str):
    """Создаёт {basename}-draft.mp4 и {basename}.fcpxml из фрагментов.

    Берёт {basename}.mp3 как звук таймлайна.
    Кладёт видео из {basename}-{N}.mp4 по таймингам из MD-файлов.
    Звук накладывается один раз в конце.
    """

    # --- Находим все MP4 фрагменты (исключая draft, idraft и video) ---
    mp4_files = sorted(
        p for p in folder.glob(f"{basename}-*.mp4")
        if not p.name.endswith("-draft.mp4")
        and not p.name.endswith("-idraft.mp4")
        and not p.name.endswith("-idraft-subtitled.mp4")
        and "-video.mp4" not in p.name
    )

    if not mp4_files:
        raise RuntimeError(
            f"Не найдены MP4-фрагменты: {basename}-*.mp4"
        )

    # --- Проверяем наличие базового MP3 ---
    mp3_path = folder / f"{basename}.mp3"
    if not mp3_path.is_file():
        raise RuntimeError(f"Не найден файл: {mp3_path}")

    # --- Пробиваем оригинальные файлы через ffprobe ---
    media_info = {}
    for mp4_path in mp4_files:
        info = _probe(mp4_path)
        media_info[mp4_path] = info
        print(f"  probe: {mp4_path.name} "
              f"{info.width}x{info.height} {info.fps} {float(info.duration):.3f}s")

    # --- Первый фрагмент даёт параметры видео ---
    first_mp4 = mp4_files[0]
    first_info = media_info[first_mp4]
    width = first_info.width - first_info.width % 2
    height = first_info.height - first_info.height % 2
    fps = first_info.fps

    # --- Собираем start/end из всех MD файлов ---
    def to_seconds(timestamp):
        h, m, rest = timestamp.split(":")
        s, ms = rest.split(".")
        return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000

    md_times = []  # [(start, end), ...]
    for i, mp4_path in enumerate(mp4_files):
        stem = mp4_path.stem
        md_candidates = [
            p for p in folder.glob("*.md")
            if p.name.startswith(stem + "-") and "prompt-video" in p.name
        ]
        if not md_candidates:
            raise RuntimeError(f"Не найден MD для {mp4_path.name}")

        content = md_candidates[0].read_text(encoding="utf-8")
        timing = re.search(
            r"\[(\d{2}:\d{2}:\d{2}\.\d{3})\s*-\s*"
            r"(\d{2}:\d{2}:\d{2}\.\d{3})\s*\|\s*",
            content,
        )
        if not timing:
            raise ValueError(f"Не найден тайминг в {md_candidates[0].name}")

        start_ts, end_ts = timing.groups()
        md_times.append((to_seconds(start_ts), to_seconds(end_ts)))

    # --- Пробиваем MP3 для определения конца таймлайна ---
    mp3_dur, _ = _probe_audio(mp3_path)
    mp3_duration = float(mp3_dur)

    # --- Вычисляем точки разрыва и длительности ---
    num_segments = len(mp4_files)
    padding_frames = 2  # кадры запаса
    padding_dur = padding_frames / fps  # длительность запаса в секундах

    # Сначала собираем все end_points
    end_points = []
    for i in range(num_segments):
        md_start, md_end = md_times[i]
        if i < num_segments - 1:
            next_md_start = md_times[i + 1][0]
            end_point = (md_end + next_md_start) / 2.0
        else:
            end_point = mp3_duration
        end_points.append(end_point)

    # Теперь вычисляем starts кумулятивно и durations
    segment_starts = []
    segment_durations = []
    cumulative = 0.0

    for i in range(num_segments):
        segment_starts.append(cumulative)
        dur_on_timeline = end_points[i] - cumulative + padding_dur
        segment_durations.append(dur_on_timeline)
        cumulative += dur_on_timeline

    # --- Извлекаем видео из каждого фрагмента (без звука) ---
    video_segments = []

    for i, mp4_path in enumerate(mp4_files):
        file_duration = float(media_info[mp4_path].duration)
        dur_on_timeline = segment_durations[i]

        # Берём видео с 0 секунд исходного файла
        # duration — сколько взять из файла (не больше чем есть)
        video_duration = min(dur_on_timeline, file_duration)

        if video_duration < dur_on_timeline:
            print(
                f"  [коррекция] {mp4_path.name}: "
                f"файл {file_duration:.3f}s < тайминг {dur_on_timeline:.3f}s"
            )

        out = folder / f"{basename}-{i+1:03d}-video.mp4"

        # Только видео, без звука. Берём с 0 секунд файла.
        cmd = [
            "ffmpeg",
            "-hide_banner", "-loglevel", "warning", "-y",
            "-i", str(mp4_path),
            "-t", str(video_duration),
            "-an",
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "18",
            str(out),
        ]

        print(f"  [{i}/{len(mp4_files)}] {mp4_path.name} (video)")
        subprocess.run(cmd, check=True, capture_output=True, text=True)

        video_segments.append(out)

    # --- Добавляем padding перед сегментами для учёта offset ---
    padded_segments = []
    cumulative = Fraction(0)  # позиция в склейке после предыдущего сегмента

    for i, (seg_path, dur) in enumerate(zip(video_segments, segment_durations)):
        start_frac = Fraction(str(segment_starts[i])).limit_denominator(1_000_000)
        seg_dur_frac = Fraction(str(dur)).limit_denominator(1_000_000)

        # Фактическая длина видеофайла (не duration на timeline!)
        seg_info = _probe(seg_path)
        actual_video_dur = float(seg_info.duration)

        pad_dur = float(start_frac - cumulative)

        if pad_dur > 0.01:
            # Добавляем чёрный экран в начало сегмента
            padded = folder / f"{basename}-{i+1:03d}-padded.mp4"
            cmd = [
                "ffmpeg", "-hide_banner", "-loglevel", "warning", "-y",
                "-f", "lavfi", "-i", f"color=c=black:s={width}x{height}:r=25:d={pad_dur}",
                "-i", str(seg_path),
                "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]",
                "-map", "[v]", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
                str(padded),
            ]
            print(f"  [{i+1}/{len(mp4_files)}] padding {pad_dur:.3f}s")
            subprocess.run(cmd, check=True, capture_output=True, text=True)
            padded_segments.append(padded)
            # Фактическая длина = padding + видео
            cumulative = start_frac + Fraction(str(actual_video_dur)).limit_denominator(1_000_000)
        else:
            padded_segments.append(seg_path)
            cumulative += Fraction(str(actual_video_dur)).limit_denominator(1_000_000)

    # --- Конкатенация видеосегментов с padding ---
    concat_file = folder / f"{basename}-concat.txt"
    concat_file.write_text(
        "".join(f"file '{p.resolve().as_posix()}'\n" for p in padded_segments),
        encoding="utf-8",
    )

    output_mp4 = folder / f"{basename}-draft.mp4"

    print(f"\nСклейка видео: {output_mp4.name}")

    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner", "-loglevel", "warning", "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", str(concat_file),
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "18",
            "-movflags", "+faststart",
            str(output_mp4),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    concat_file.unlink(missing_ok=True)
    print(f"  Готово: {output_mp4.name}")

    # --- Удаляем промежуточные файлы ---
    for seg in video_segments:
        seg.unlink(missing_ok=True)
    for seg in padded_segments:
        if seg not in video_segments:
            seg.unlink(missing_ok=True)

    # --- Добавляем звук из MP3 ---
    print(f"\nДобавление аудио: {mp3_path.name}")

    final_mp4 = folder / f"{basename}-final.mp4"

    cmd = [
        "ffmpeg",
        "-hide_banner", "-loglevel", "warning", "-y",
        "-i", str(output_mp4),
        "-i", str(mp3_path),
        "-c:v", "copy",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "48000",
        "-ac", "2",
        "-map", "0:v:0",
        "-map", "1:a:0",
        "-movflags", "+faststart",
        str(final_mp4),
    ]

    subprocess.run(cmd, check=True, capture_output=True, text=True)
    print(f"  Готово: {final_mp4.name}")

    # Переименовываем в финальный
    output_mp4.unlink(missing_ok=True)
    final_mp4.rename(output_mp4)
    print(f"  -> {output_mp4.name}")

    # --- Замеряем реальную длину draft.mp4 ---
    draft_info = _probe(output_mp4)
    video_duration = draft_info.duration

    # --- Создаём FCPXML ---
    fcpxml = folder / f"{basename}.fcpxml"
    fcpxml.write_text(
        _make_fcpxml(mp4_files, segment_durations, segment_starts, mp3_path, basename, video_duration),
        encoding="utf-8",
        newline="\n",
    )
    print(f"  Готово: {fcpxml.name}")

    # --- Выводим монтажный лист ---
    offset = Fraction(0)
    print("\n=== МОНТАЖНЫЙ ЛИСТ ===")

    for i, (mp4_path, dur) in enumerate(zip(mp4_files, segment_durations), 1):
        end = offset + Fraction(str(dur)).limit_denominator(1_000_000)
        file_dur = float(media_info[mp4_path].duration)
        print(
            f"{i:02d}. timeline "
            f"{float(offset):.3f}–{float(end):.3f}s | "
            f"source {basename}-{i:03d}.mp4 0-{file_dur:.3f}s"
        )
        offset = end

    print(f"\nDraft длительность: {float(offset):.3f} с")
    print(f"Draft: {output_mp4}")
    print(f"FCPXML: {fcpxml}")


def _srt_timestamp(seconds: float) -> str:
    """Секунды -> таймкод SRT (HH:MM:SS,mmm)."""

    ms_total = round(seconds * 1000)
    h, rem = divmod(ms_total, 3600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _idraft(folder: Path, basename: str, fragments: dict):
    """Создаёт {basename}-idraft.mp4: слайдшоу из статичных изображений
    сегментов поверх оригинального MP3.

    Изображение {basename}-{N}.png показывается от начала до конца
    тайминга сегмента N (тайминг читается из секции `## Time` файла
    `{basename}-{N}-prompt-video.md`, при отсутствии — из
    `{basename}-{N}-segment.md`). Звук — оригинальный MP3 целиком,
    накладывается один раз. Дополнительно создаётся
    {basename}-idraft.srt (титр — имя png-файла без расширения на
    время каждого сегмента) и вшивается в mp4 дорожкой mov_text.
    """

    # --- Проверяем наличие базового MP3 ---
    mp3_path = folder / f"{basename}.mp3"
    if not mp3_path.is_file():
        raise RuntimeError(f"Не найден файл: {mp3_path}")

    def to_seconds(timestamp):
        h, m, rest = timestamp.split(":")
        s, ms = rest.split(".")
        return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000

    # --- Собираем png + тайминги сегментов ---
    segments = []  # [(png_path, start_sec, end_sec), ...]
    for number in sorted(fragments):
        png_path = folder / f"{basename}-{number:03d}.png"
        if not png_path.is_file():
            raise RuntimeError(f"Не найдено изображение: {png_path.name}")

        md_path = folder / f"{basename}-{number:03d}-prompt-video.md"
        if not md_path.is_file():
            md_path = folder / f"{basename}-{number:03d}-segment.md"
        if not md_path.is_file():
            raise RuntimeError(
                f"Не найден MD с таймингом для сегмента {number:03d}"
            )

        content = md_path.read_text(encoding="utf-8")
        timing = re.search(
            r"\[(\d{2}:\d{2}:\d{2}\.\d{3})\s*-\s*"
            r"(\d{2}:\d{2}:\d{2}\.\d{3})\s*\|\s*",
            content,
        )
        if not timing:
            raise ValueError(f"Не найден тайминг в {md_path.name}")

        start_sec = to_seconds(timing.group(1))
        end_sec = to_seconds(timing.group(2))
        if end_sec <= start_sec:
            raise ValueError(
                f"Некорректный тайминг в {md_path.name}: "
                f"конец {end_sec} не позже начала {start_sec}"
            )

        segments.append((png_path, start_sec, end_sec))

    # --- Параметры видео берём из первого изображения ---
    result = subprocess.run(
        [
            "ffprobe",
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height",
            "-of", "json",
            str(segments[0][0]),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    stream = (json.loads(result.stdout).get("streams") or [{}])[0]
    width = int(stream.get("width") or 0)
    height = int(stream.get("height") or 0)
    if width <= 0 or height <= 0:
        raise RuntimeError(
            f"Не определены размеры изображения: {segments[0][0].name}"
        )
    width -= width % 2
    height -= height % 2

    # --- Одна команда ffmpeg: N статичных входов + MP3 ---
    count = len(segments)
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-y"]
    for png_path, start_sec, end_sec in segments:
        duration = end_sec - start_sec
        cmd += ["-loop", "1", "-t", f"{duration:.3f}", "-i", str(png_path)]
    cmd += ["-i", str(mp3_path)]

    filter_parts = [
        f"[{i}:v]fps={IDRAFT_FPS},scale={width}:{height},"
        f"setsar=1,format=yuv420p[v{i}]"
        for i in range(count)
    ]
    filter_parts.append(
        "".join(f"[v{i}]" for i in range(count))
        + f"concat=n={count}:v=1:a=0[vout]"
    )

    output_mp4 = folder / f"{basename}-idraft.mp4"
    print(
        f"\nСклейка слайдшоу: {count} изображений -> {output_mp4.name}"
    )

    cmd += [
        "-filter_complex", ";".join(filter_parts),
        "-map", "[vout]",
        "-map", f"{count}:a",
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", "18",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "48000",
        "-ac", "2",
        "-movflags", "+faststart",
        str(output_mp4),
    ]

    subprocess.run(cmd, check=True, capture_output=True, text=True)
    print(f"  Готово: {output_mp4.name}")

    # --- Титры: имя png-файла на время каждого сегмента (SRT -> mov_text) ---
    srt_path = folder / f"{basename}-idraft.srt"
    srt_blocks = []
    for i, (png_path, start_sec, end_sec) in enumerate(segments, 1):
        srt_blocks.append(
            f"{i}\n"
            f"{_srt_timestamp(start_sec)} --> {_srt_timestamp(end_sec)}\n"
            f"{png_path.stem}\n"
        )
    srt_path.write_text("\n".join(srt_blocks), encoding="utf-8")
    print(f"  Готово: {srt_path.name}")

    print(f"\nВшивание титров: {output_mp4.name}")
    subtitled_mp4 = folder / f"{basename}-idraft-subtitled.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner", "-loglevel", "warning", "-y",
            "-i", str(output_mp4),
            "-i", str(srt_path),
            "-c", "copy",
            "-c:s", "mov_text",
            "-movflags", "+faststart",
            str(subtitled_mp4),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    subtitled_mp4.replace(output_mp4)
    print(f"  Готово: {output_mp4.name} (с титрами)")


def _probe_audio(path: Path) -> tuple[Fraction, int]:
    """Возвращает (duration, sample_rate) для аудиофайла через ffprobe."""

    def as_fraction(value):
        return Fraction(str(value)).limit_denominator(1_000_000)

    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration:format_tags=sample_rate",
        "-of", "json",
        str(path),
    ]

    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    info = json.loads(result.stdout)
    format_info = info.get("format", {})

    duration_raw = format_info.get("duration")
    if not duration_raw:
        raise RuntimeError(f"Не найден duration в {path}")

    return as_fraction(duration_raw), int(format_info.get("sample_rate", 48000))


def _probe(path: Path):
    """Возвращает информацию о видеофайле через ffprobe."""
    result = subprocess.run(
        [
            "ffprobe",
            "-v", "error",
            "-show_entries",
            "stream=codec_type,avg_frame_rate,r_frame_rate,width,height:"
            "format=duration",
            "-of", "json",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    data = json.loads(result.stdout)
    streams = data.get("streams") or []

    video = next(
        (s for s in streams if s.get("codec_type") == "video"),
        None,
    )

    if video is None:
        raise RuntimeError(f"Нет видеопотока: {path}")

    duration_raw = (data.get("format") or {}).get("duration")

    if duration_raw in (None, "N/A"):
        raise RuntimeError(f"Не определена длительность: {path}")

    fps_raw = video.get("avg_frame_rate") or video.get("r_frame_rate")

    try:
        fps = Fraction(fps_raw)
    except (ValueError, TypeError, ZeroDivisionError) as exc:
        raise RuntimeError(
            f"Некорректный FPS {fps_raw!r}: {path}"
        ) from exc

    width = int(video.get("width") or 0)
    height = int(video.get("height") or 0)

    if fps <= 0 or width <= 0 or height <= 0:
        raise RuntimeError(f"Некорректные параметры видео: {path}")

    @dataclass
    class MediaInfo:
        duration: Fraction
        fps: Fraction
        width: int
        height: int

    return MediaInfo(
        duration=as_fraction(duration_raw),
        fps=fps,
        width=width,
        height=height,
    )


def as_fraction(value):
    return Fraction(str(value)).limit_denominator(1_000_000)


def fcpx_time(value):
    if value.denominator == 1:
        return f"{value.numerator}s"
    return f"{value.numerator}/{value.denominator}s"


def xml_escape(value):
    return html.escape(value, quote=True)


def _make_fcpxml(mp4_files: list[Path], durations: list[float], starts: list[float], mp3_path: Path, name: str, video_duration: Fraction) -> str:
    """Генерирует FCPXML 1.9 из списка файлов, длительностей, смещений и MP3."""

    # FPS берём из первого файла
    first_mp4 = mp4_files[0]
    first_info = _probe(first_mp4)
    fps = first_info.fps
    width = first_info.width - first_info.width % 2
    height = first_info.height - first_info.height % 2

    # Пробиваем MP3
    mp3_dur, mp3_sr = _probe_audio(mp3_path)

    assets = []
    ids = {}

    for i, (mp4_path, dur) in enumerate(zip(mp4_files, durations), 1):
        ref = f"r{i}"
        abs_path = mp4_path.resolve()
        dur_frac = Fraction(str(dur)).limit_denominator(1_000_000)
        ids[i] = ref

        assets.append(
            f'        <asset id="{ref}" '
            f'name="{xml_escape(mp4_path.name)}" '
            f'uid="{xml_escape(str(abs_path))}" '
            f'duration="{fcpx_time(dur_frac)}" '
            f'hasVideo="1" '
            f'hasAudio="1">'
            f'<media-rep kind="original-media" '
            f'src="{xml_escape(abs_path.as_uri())}"/>'
            f'</asset>'
        )

    # Добавляем MP3 как аудио-ресурс
    mp3_ref = f"r{len(mp4_files) + 1}"
    mp3_abs = mp3_path.resolve()
    ids[mp3_path] = mp3_ref

    assets.append(
        f'        <asset id="{mp3_ref}" '
        f'name="{xml_escape(mp3_path.name)}" '
        f'uid="{xml_escape(str(mp3_abs))}" '
        f'duration="{fcpx_time(mp3_dur)}" '
        f'hasVideo="0" '
        f'hasAudio="1">'
        f'<media-rep kind="original-media" '
        f'src="{xml_escape(mp3_abs.as_uri())}"/>'
        f'</asset>'
    )

    # Видео-клипы
    video_clips = []
    for i, (mp4_path, dur) in enumerate(zip(mp4_files, durations), 1):
        start_on_timeline = starts[i - 1]
        dur_frac = Fraction(str(dur)).limit_denominator(1_000_000)
        offset_frac = Fraction(str(start_on_timeline)).limit_denominator(1_000_000)

        video_clips.append(
            f'                        <asset-clip '
            f'name="{xml_escape(mp4_path.stem)} [{i:02d}]" '
            f'ref="{ids[i]}" lane="1" '
            f'offset="{fcpx_time(offset_frac)}" '
            f'start="0s" '
            f'duration="{fcpx_time(dur_frac)}" '
            f'enabled="1"/>'
        )

    # Аудио-клип на длину видео (не больше MP3)
    audio_clip_dur = min(video_duration, mp3_dur)
    audio_clip = (
        f'                        <asset-clip '
        f'name="{xml_escape(mp3_path.stem)}" '
        f'ref="{mp3_ref}" lane="-1" '
        f'offset="0s" '
        f'start="0s" '
        f'duration="{fcpx_time(audio_clip_dur)}" '
        f'enabled="1"/>'
    )

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.9">
    <resources>
        <format id="r-format"
                name="FFVideoFormat{width}x{height}"
                frameDuration="{fcpx_time(1 / fps)}"
                width="{width}"
                height="{height}"
                colorSpace="1-1-1 (Rec. 709)"/>
{chr(10).join(assets)}
    </resources>
    <library>
        <event name="{xml_escape(name)}">
            <project name="{xml_escape(name)}">
                <sequence format="r-format"
                          duration="{fcpx_time(video_duration)}"
                          tcStart="0s"
                          tcFormat="NDF"
                          audioLayout="stereo"
                          audioRate="48k">
                    <spine>
                        <gap name="Timeline" offset="0s" duration="{fcpx_time(video_duration)}">
{chr(10).join(video_clips)}
                            {audio_clip}
                        </gap>
                    </spine>
                </sequence>
            </project>
        </event>
    </library>
</fcpxml>
"""


def read_character_prompt(path: Path) -> str:
    """Английский промпт для Qwen Image из раздела «Image Prompt»
    файла описания персонажа."""
    content = path.read_text(encoding="utf-8")
    match = re.search(
        r"##\s*Image\s+Prompt\s*\n(.*?)(?=\n## |\Z)",
        content,
        re.DOTALL | re.IGNORECASE,
    )
    if not match:
        raise ValueError(
            f"Не найден раздел «Image Prompt» в {path.name}"
        )
    prompt = match.group(1).strip()
    if not prompt:
        raise ValueError(f"Пустой промпт в {path.name}")
    return prompt


def discover_characters(folder: Path):
    """Находит все {basename}-character-{N}.md и группирует по basename.

    Возвращает basename и словарь {номер: путь}. Нумерация N — целое
    число (не три цифры, в отличие от сегментов).
    """
    characters: dict[str, dict[int, Path]] = {}

    for path in folder.glob("*.md"):
        match = CHARACTER_FILE_RE.match(path.name)
        if not match:
            continue
        basename = match.group("basename")
        number = int(match.group("num"))
        characters.setdefault(basename, {})[number] = path

    if not characters:
        raise RuntimeError(
            f"Не найдены файлы *-character-N.md в {folder}. "
            "Сначала запусти characters.py."
        )

    if len(characters) > 1:
        names = ", ".join(sorted(characters))
        raise RuntimeError(
            f"В папке обнаружено несколько basename: {names}. "
            "Используй отдельную папку для каждого ролика."
        )

    basename = next(iter(characters))
    return basename, characters[basename]


def run_character(folder: Path, basename: str, characters: dict,
                  seed: int | None = None):
    """Генерирует изображения персонажей через ComfyUI.

    Для каждого {basename}-character-{N}.md:

    1. Qwen Image text-to-image по разделу «Image Prompt» — начальный
       кадр {basename}-character-{N}.png.
    2. Qwen Image Edit поверх начального кадра — close look
       ({basename}-character-{N}-close.png): для человека это лицо,
       для других типов персонажей — характерная крупная деталь.
    3. Qwen Image Edit поверх начального кадра — виды сбоку
       (-side.png) и сзади (-back.png).

    Уже готовые файлы пропускаются — генерацию можно прерывать
    и возобновлять.
    """
    client = ComfyClient()
    t2i = QwenT2IAdapter()
    edit = QwenEditAdapter()

    try:
        print(f"\nGenerating characters: {basename}")
        print(f"Characters: {len(characters)}\n")

        for number in sorted(characters):
            md_path = characters[number]
            image_path = folder / f"{basename}-character-{number}.png"
            close_path = folder / f"{basename}-character-{number}-close.png"

            # --- Этап 1: начальный кадр (text-to-image) ---
            if image_path.exists():
                print(
                    f"[{number}] SKIP: {image_path.name} уже существует"
                )
            else:
                prompt = read_character_prompt(md_path)
                print(f"[{number}] Генерация начального кадра {image_path.name}")
                result = t2i.generate(
                    prompt=prompt,
                    client=client,
                    seed=seed,
                    output_path=str(image_path),
                )
                print(f"  OK: {image_path.name} ({result.size_bytes} bytes)")

            # Тип персонажа — для close look (лицо у человека,
            # крупная деталь у остальных).
            character_type = "человек"
            type_match = re.search(
                r"##\s*Тип\s*\n+([^\n]+)",
                md_path.read_text(encoding="utf-8"),
            )
            if type_match:
                character_type = type_match.group(1).strip().lower()

            if "человек" in character_type or "human" in character_type:
                close_subject = (
                    "a close-up portrait of the character's face"
                )
            else:
                close_subject = (
                    "a close-up view of the character's most characteristic "
                    "detail (face or head for animals, front grille and "
                    "headlights for vehicles, the object itself for items)"
                )

            # --- Этап 2: close look (image edit) ---
            if close_path.exists():
                print(f"[{number}] SKIP: {close_path.name} уже существует")
            else:
                close_prompt = (
                    f"Using <image_1> as the exact reference, generate "
                    f"{close_subject} of this exact character. Keep the "
                    f"face, skin tone, eye color, hair, and all facial "
                    f"details consistent with <image_1>. Same plain "
                    f"neutral background, same even soft uniform lighting. "
                    f"Photorealistic, sharp focus on the character."
                )
                print(f"[{number}] Генерация close look {close_path.name}")
                result = edit.generate(
                    prompt=close_prompt,
                    images=[str(image_path)],
                    client=client,
                    seed=seed,
                    output_path=str(close_path),
                )
                print(f"  OK: {close_path.name} ({result.size_bytes} bytes)")

            # --- Этап 3: виды сбоку и сзади (image edit) ---
            for view, instruction in CHARACTER_VIEWS.items():
                view_path = folder / (
                    f"{basename}-character-{number}-{view}.png"
                )
                if view_path.exists():
                    print(f"[{number}] SKIP: {view_path.name} уже существует")
                    continue
                print(f"[{number}] Генерация вида {view}: {view_path.name}")
                result = edit.generate(
                    prompt=instruction,
                    images=[str(image_path)],
                    client=client,
                    seed=seed,
                    output_path=str(view_path),
                )
                print(f"  OK: {view_path.name} ({result.size_bytes} bytes)")

        print(f"\nГотово: персонажи в {folder}")
    finally:
        client.close()


def run_image(folder: Path, basename: str, fragments: dict, seed: int | None = None):
    """Генерирует изображения для всех фрагментов через ComfyUI."""

    client = ComfyClient()
    adapter = QwenT2IAdapter()

    try:
        print(f"\nGenerating images: {basename}")
        print(f"Fragments: {len(fragments)}\n")

        generated = 0
        skipped = 0

        for number in sorted(fragments):
            md_path = fragments[number]
            image_name = f"{basename}-{number:03d}.png"

            prompt = read_prompt(md_path, "image")

            # Пропускаем уже готовые изображения — это позволяет
            # возобновлять генерацию после обрыва.
            image_path = folder / image_name
            if image_path.exists():
                print(f"[{number:03d}] SKIP: {image_path.name} уже существует")
                skipped += 1
                continue

            print(f"[{number:03d}] Generating {image_name}")

            result = adapter.generate(
                prompt=prompt,
                client=client,
                seed=seed,
                output_path=str(image_path),
            )

            print(f"  OK: {image_name} ({result.size_bytes} bytes)")
            generated += 1

        print(f"\nAll images generated: {generated}, skipped: {skipped}")
    finally:
        client.close()


# Регулярки разбора разделов «Edit»/«Images» в *-prompt-image.md.
EDIT_SECTION_RE = re.compile(
    r"##\s*Edit\s*[—-]\s*Qwen Image Edit\s*\n(.*?)(?=\n## |\Z)",
    re.DOTALL,
)
IMAGES_SECTION_RE = re.compile(
    r"##\s*Images\s*\n(.*?)(?=\n## |\Z)",
    re.DOTALL,
)
IMAGE_REF_RE = re.compile(
    r"\{\s*image:\s*(?P<image>\d+)\s*,\s*person:\s*(?P<person>\d+)"
    r"\s*,\s*look:\s*(?P<look>\w+)\s*\}"
)


def read_edit_sections(path: Path):
    """Разделы «Edit — Qwen Image Edit» и «Images» из MD-файла кадра.

    Возвращает (edit_prompt, images) — текст промпта редактирования
    и список {image, person, look}; если разделов нет — (None, None).
    """
    content = path.read_text(encoding="utf-8")
    edit_match = EDIT_SECTION_RE.search(content)
    images_match = IMAGES_SECTION_RE.search(content)
    if not edit_match or not images_match:
        return None, None
    edit_prompt = edit_match.group(1).strip()
    images = [
        {
            "image": int(m.group("image")),
            "person": int(m.group("person")),
            "look": m.group("look"),
        }
        for m in IMAGE_REF_RE.finditer(images_match.group(1))
    ]
    if not edit_prompt or not images:
        return None, None
    return edit_prompt, images


def run_edit(folder: Path, basename: str, fragments: dict,
             seed: int | None = None):
    """Редактирование кадров с персонажами через Qwen Image Edit.

    Сканирует все {basename}-{NNN}-prompt-image.md. Если в файле есть
    разделы «Edit — Qwen Image Edit» и «Images» — запускает
    редактирование: первым изображением идёт исходный кадр
    {basename}-{NNN}.png (он же <image_1>), далее — png-образы
    персонажей, уже залитые в comfy/input режимами character/image.
    Результат сохраняется в {basename}-{NNN}-edit.png и заливается
    в comfy/input — режим video использует его как первый кадр.

    Режим активен, только если существует картинка хотя бы одного
    (первого) персонажа: {basename}-character-1.png.
    """
    first_character_png = folder / f"{basename}-character-1.png"
    if not first_character_png.is_file():
        raise RuntimeError(
            f"Режим edit недоступен: нет изображения первого персонажа "
            f"{first_character_png.name}. Сначала запусти --mode character."
        )

    # Образы персонажей: person -> look -> путь. Адаптер edit сам
    # загружает каждый png в comfy/input при вызове — ручная загрузка
    # не нужна.
    looks_by_person: dict[int, dict[str, Path]] = {}
    for png_path in sorted(folder.glob(f"{basename}-character-*.png")):
        m = re.match(
            rf"^{re.escape(basename)}-character-(?P<person>\d+)"
            rf"(?P<suffix>-close|-side|-back)?\.png$",
            png_path.name,
        )
        if not m:
            continue
        person = int(m.group("person"))
        look = {
            "": "front", "-close": "close",
            "-side": "side", "-back": "back",
        }[m.group("suffix") or ""]
        looks_by_person.setdefault(person, {})[look] = png_path

    client = ComfyClient()
    edit_adapter = QwenEditAdapter()

    try:
        print(f"\nEditing frames: {basename}")

        generated = 0
        skipped = 0
        no_edit = 0

        for number in sorted(fragments):
            md_path = fragments[number]
            edit_path = folder / f"{basename}-{number:03d}-edit.png"

            edit_prompt, images = read_edit_sections(md_path)
            if edit_prompt is None:
                no_edit += 1
                continue

            if edit_path.exists():
                print(f"[{number:03d}] SKIP: {edit_path.name} уже существует")
                skipped += 1
                continue

            source_path = folder / f"{basename}-{number:03d}.png"
            if not source_path.is_file():
                raise RuntimeError(
                    f"[{number:03d}] Нет исходного кадра "
                    f"{source_path.name} — сначала запусти --mode image."
                )

            # Линейная логика: <image_1> — исходный кадр сцены,
            # N-й элемент массива Images — это <image_{N+1}> (png
            # персонажа person в ракурсе look). Порядок элементов
            # массива и есть порядок изображений, подаваемых в edit.
            input_images = [source_path]
            for item in images:
                person = item["person"]
                look = item["look"]
                if person not in looks_by_person:
                    raise RuntimeError(
                        f"[{number:03d}] В Images указан персонаж {person}, "
                        f"но его образов нет в {folder}."
                    )
                if look not in looks_by_person[person]:
                    available = ", ".join(sorted(looks_by_person[person]))
                    raise RuntimeError(
                        f"[{number:03d}] У персонажа {person} нет образа "
                        f"{look!r} (доступны: {available})."
                    )
                input_images.append(looks_by_person[person][look])

            print(
                f"[{number:03d}] Редактирование: "
                f"{len(input_images)} изображений -> {edit_path.name}"
            )
            result = edit_adapter.generate(
                prompt=edit_prompt,
                images=[str(p) for p in input_images],
                client=client,
                seed=seed,
                output_path=str(edit_path),
            )
            print(f"  OK: {edit_path.name} ({result.size_bytes} bytes)")
            generated += 1

        print(
            f"\nAll edits generated: {generated}, skipped: {skipped}, "
            f"без разделов Edit: {no_edit}"
        )
    finally:
        client.close()


def run_video(folder: Path, basename: str, fragments: dict,
              seed: int | None = None, engine: str = "ltx"):
    """Генерирует видео для всех фрагментов.

    engine: "ltx" — LTX i2v (по умолчанию); "pika" — Pika H3 ref2va
    (кадр подаётся картинкой-референсом всегда, аудио — если найден
    сегментный wav {basename}-{NNN}.wav).
    """

    client = ComfyClient()
    adapter = LTXI2VAdapter() if engine == "ltx" else PikaH3Ref2VAAdapter()

    try:
        # --- Собираем start/end из всех MD файлов ---
        def to_seconds(timestamp):
            h, m, rest = timestamp.split(":")
            s, ms = rest.split(".")
            return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000

        md_times = []
        numbers = sorted(fragments)
        for number in numbers:
            md_path = fragments[number]
            content = md_path.read_text(encoding="utf-8")
            timing = re.search(
                r"\[(\d{2}:\d{2}:\d{2}\.\d{3})\s*-\s*"
                r"(\d{2}:\d{2}:\d{2}\.\d{3})\s*\|\s*",
                content,
            )
            if not timing:
                raise ValueError(f"Не найден тайминг в {md_path.name}")

            start_ts, end_ts = timing.groups()
            md_times.append((to_seconds(start_ts), to_seconds(end_ts)))

        # --- Пробиваем MP3 для определения конца таймлайна ---
        mp3_path = folder / f"{basename}.mp3"
        if not mp3_path.is_file():
            raise RuntimeError(f"Не найден файл: {mp3_path}")
        mp3_dur, _ = _probe_audio(mp3_path)
        mp3_duration = float(mp3_dur)

        # --- Вычисляем точки разрыва и длительности ---
        num_segments = len(numbers)
        padding_frames = 2
        fps = 25
        padding_dur = padding_frames / fps

        end_points = []
        for i in range(num_segments):
            md_start, md_end = md_times[i]
            if i < num_segments - 1:
                next_md_start = md_times[i + 1][0]
                end_point = (md_end + next_md_start) / 2.0
            else:
                end_point = mp3_duration
            end_points.append(end_point)

        segment_starts = []
        segment_durations = []
        cumulative = 0.0
        for i in range(num_segments):
            segment_starts.append(cumulative)
            dur_on_timeline = end_points[i] - cumulative + padding_dur
            segment_durations.append(dur_on_timeline)
            cumulative += dur_on_timeline

        print(f"\nGenerating videos: {basename}")
        print(f"Fragments: {len(fragments)}\n")

        generated = 0
        skipped = 0

        for idx, number in enumerate(numbers):
            video_path = folder / f"{basename}-{number:03d}.mp4"

            # Пропускаем уже готовые видеофрагменты — это позволяет
            # возобновлять генерацию с первого отсутствующего кадра.
            if video_path.exists():
                print(f"[{number:03d}] SKIP: {video_path.name} уже существует")
                skipped += 1
                continue

            md_path = fragments[number]
            # Если режим edit создал отредактированный кадр
            # {basename}-{NNN}-edit.png, видео основывается на нём;
            # иначе — на исходном {basename}-{NNN}.png.
            edit_path = folder / f"{basename}-{number:03d}-edit.png"
            image_path = folder / f"{basename}-{number:03d}.png"
            if edit_path.is_file():
                image_path = edit_path
            image_name = image_path.name

            prompt = read_prompt(md_path, "video")

            # Аудио-референс для Pika: сегментный wav из segmentation.py.
            audio_path = folder / f"{basename}-{number:03d}.wav"
            has_audio = audio_path.is_file()

            # Длительность: LTX недогенерирует, поэтому запрашиваем
            # с запасом (+DURATION_MARGIN) — лишние кадры будут
            # подрезаны под таймлайн в _draft; Pika запрашиваем без запаса.
            if engine == "pika":
                duration = segment_durations[idx]
            else:
                duration = segment_durations[idx] + DURATION_MARGIN

            audio_note = " +audio" if (engine == "pika" and has_audio) else ""
            print(
                f"[{number:03d}] {image_name} "
                f"({duration:.3f} sec{audio_note})"
            )

            if engine == "pika":
                prompt = build_pika_prompt(prompt, has_audio)
                result = adapter.generate(
                    prompt=prompt,
                    client=client,
                    images=[str(image_path)],
                    audios=[str(audio_path)] if has_audio else None,
                    duration=duration,
                    seed=seed,
                    output_path=str(video_path),
                )
            else:
                result = adapter.generate(
                    image=str(image_path),
                    prompt=prompt,
                    client=client,
                    duration=duration,
                    fps=fps,
                    seed=seed,
                    output_path=str(video_path),
                )

            print(f"  OK: {video_path.name} ({result.size_bytes} bytes)")
            generated += 1

        print(f"\nAll videos generated: {generated}, skipped: {skipped}")
    finally:
        client.close()



def main():
    parser = argparse.ArgumentParser(
        description="Batch renderer for ComfyUI video fragments."
    )

    parser.add_argument(
        "folder",
        type=Path,
        help="Папка с MD-файлами фрагментов.",
    )

    parser.add_argument(
        "--mode",
        choices=["all", "image", "video", "draft", "idraft", "character", "edit"],
        default="all",
        help="Режим генерации: all (по умолчанию), image, video, draft, "
        "idraft (слайдшоу из png поверх MP3, без генерации видео), "
        "character (изображения персонажей из *-character-N.md: "
        "начальный кадр, close look, виды сбоку и сзади) или edit "
        "(редактирование кадров с персонажами через Qwen Image Edit по "
        "разделам Edit/Images в *-prompt-image.md; активен, если есть "
        "картинка первого персонажа).",
    )

    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="Seed для генератора картинок/видео (необязательно).",
    )

    parser.add_argument(
        "--engine",
        choices=list(VIDEO_ENGINES),
        default="ltx",
        help="Движок генерации видео: ltx (по умолчанию) или pika. "
        "Имеет значение только в режимах video и all.",
    )

    args = parser.parse_args()

    folder = args.folder.resolve()

    if not folder.is_dir():
        parser.error(f"Папка не найдена: {folder}")

    if args.mode == "draft":
        basename, _ = discover_fragments(folder, "image")
        _draft(folder, basename)
        return

    if args.mode == "idraft":
        idraft_basename, idraft_fragments = discover_fragments(
            folder, "image"
        )
        _idraft(folder, idraft_basename, idraft_fragments)
        return

    if args.mode == "character":
        char_basename, characters = discover_characters(folder)
        numbers = sorted(characters)
        print(f"Folder:    {folder}")
        print(f"Basename:  {char_basename}")
        print(f"Mode:      {args.mode}")
        print(f"Characters: {len(numbers)}")
        run_character(folder, char_basename, characters, seed=args.seed)
        return

    if args.mode == "edit":
        basename, fragments = discover_fragments(folder, "image")
        print(f"Folder:    {folder}")
        print(f"Basename:  {basename}")
        print(f"Mode:      {args.mode}")
        print(f"Fragments: {len(fragments)}")
        run_edit(folder, basename, fragments, seed=args.seed)
        return

    if args.mode == "all":
        # Персонажи — необязательный этап: если *-character-N.md нет,
        # генерация персонажей просто пропускается и all не прерывается.
        try:
            char_basename, characters = discover_characters(folder)
        except RuntimeError as exc:
            print(f"\nПерсонажи пропущены: {exc}")
        else:
            run_character(folder, char_basename, characters, seed=args.seed)

        # Image-фрагменты
        img_basename, img_fragments = discover_fragments(
            folder, "image"
        )
        run_image(folder, img_basename, img_fragments, seed=args.seed)

        # Edit-фрагменты — между image и video; активен, только если
        # есть картинка первого персонажа (иначе просто пропускается).
        if (folder / f"{img_basename}-character-1.png").is_file():
            run_edit(folder, img_basename, img_fragments, seed=args.seed)
        else:
            print("\nEdit пропущен: нет изображения первого персонажа")

        # Video-фрагменты
        vid_basename, vid_fragments = discover_fragments(
            folder, "video"
        )
        run_video(folder, vid_basename, vid_fragments, seed=args.seed,
                  engine=args.engine)

        # Draft
        _draft(folder, img_basename)


    else:
        basename, fragments = discover_fragments(
            folder,
            args.mode,
        )

        numbers = sorted(fragments)

        print(f"Folder:    {folder}")
        print(f"Basename:  {basename}")
        print(f"Mode:      {args.mode}")
        print(f"Fragments: {len(numbers)}")
        print(
            f"Range:     {numbers[0]:03d} - {numbers[-1]:03d}"
        )

        # Проверяем наличие пропусков в нумерации.
        expected = set(range(1, numbers[-1] + 1))
        missing = sorted(expected - set(numbers))

        if missing:
            raise RuntimeError(
                "Обнаружены пропуски в нумерации: "
                + ", ".join(f"{n:03d}" for n in missing)
            )

        if args.mode == "image":
            run_image(folder, basename, fragments, seed=args.seed)
        else:
            run_video(folder, basename, fragments, seed=args.seed,
                      engine=args.engine)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        sys.exit(130)
    except Exception as exc:
        print(f"\nERROR: {exc}", file=sys.stderr)
        sys.exit(1)
