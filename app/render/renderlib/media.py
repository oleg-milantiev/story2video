"""Пробники медиафайлов через ffprobe и работа с точными дробями."""

import json
import subprocess
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path


def as_fraction(value) -> Fraction:
    """Число -> Fraction с ограничением знаменателя (для ffprobe-строк)."""
    return Fraction(str(value)).limit_denominator(1_000_000)


@dataclass
class MediaInfo:
    """Параметры видеофайла (длительность — точная дробь)."""
    duration: Fraction
    fps: Fraction
    width: int
    height: int


def probe(path: Path) -> MediaInfo:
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

    return MediaInfo(
        duration=as_fraction(duration_raw),
        fps=fps,
        width=width,
        height=height,
    )


def probe_image_size(path: Path) -> tuple[int, int]:
    """Возвращает (width, height) изображения через ffprobe."""
    result = subprocess.run(
        [
            "ffprobe",
            "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height",
            "-of", "json",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    stream = (json.loads(result.stdout).get("streams") or [{}])[0]
    width = int(stream.get("width") or 0)
    height = int(stream.get("height") or 0)
    if width <= 0 or height <= 0:
        raise RuntimeError(f"Не определены размеры изображения: {path.name}")
    return width, height


def probe_audio(path: Path) -> tuple[Fraction, int]:
    """Возвращает (duration, sample_rate) для аудиофайла через ffprobe."""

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
