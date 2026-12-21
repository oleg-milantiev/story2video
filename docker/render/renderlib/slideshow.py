"""Слайдшоу-черновик: {basename}-slideshow.mp4 из статичных PNG поверх MP3.

Изображение {basename}-{N}.png показывается от начала до конца
тайминга сегмента N (тайминг читается из секции `## Time` файла
`{basename}-{N}-prompt-video.md`, при отсутствии — из
`{basename}-{N}-segment.md`). Звук — оригинальный MP3 целиком,
накладывается один раз. Дополнительно создаётся {basename}-slideshow.srt
(титр — имя png-файла без расширения на время каждого сегмента) и
вшивается в mp4 дорожкой mov_text.
"""

import subprocess
from pathlib import Path

from .fragments import read_timing
from .media import probe_image_size

# Частота кадров для slideshow (слайдшоу из статичных изображений).
SLIDESHOW_FPS = 24


def _srt_timestamp(seconds: float) -> str:
    """Секунды -> таймкод SRT (HH:MM:SS,mmm)."""

    ms_total = round(seconds * 1000)
    h, rem = divmod(ms_total, 3600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def build_slideshow(folder: Path, basename: str, fragments: dict):
    """Создаёт {basename}-slideshow.mp4: слайдшоу из статичных изображений
    сегментов поверх оригинального MP3, с вшитыми титрами."""

    # --- Проверяем наличие базового MP3 ---
    mp3_path = folder / f"{basename}.mp3"
    if not mp3_path.is_file():
        raise RuntimeError(f"Не найден файл: {mp3_path}")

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

        start_sec, end_sec = read_timing(
            md_path.read_text(encoding="utf-8"), md_path.name
        )
        if end_sec <= start_sec:
            raise ValueError(
                f"Некорректный тайминг в {md_path.name}: "
                f"конец {end_sec} не позже начала {start_sec}"
            )

        segments.append((png_path, start_sec, end_sec))

    # --- Параметры видео берём из первого изображения ---
    width, height = probe_image_size(segments[0][0])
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
        f"[{i}:v]fps={SLIDESHOW_FPS},scale={width}:{height},"
        f"setsar=1,format=yuv420p[v{i}]"
        for i in range(count)
    ]
    filter_parts.append(
        "".join(f"[v{i}]" for i in range(count))
        + f"concat=n={count}:v=1:a=0[vout]"
    )

    output_mp4 = folder / f"{basename}-slideshow.mp4"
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
    srt_path = folder / f"{basename}-slideshow.srt"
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
    subtitled_mp4 = folder / f"{basename}-slideshow-subtitled.mp4"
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
