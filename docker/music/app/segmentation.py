#!/usr/bin/env python3
"""Сегментация входного mp3 по границам из *-segment.md.

Читает папку проекта, находит в ней mp3 и файлы {basename}-NNN-segment.md
(общий обзор {basename}-000-segment.md пропускается). Для каждого сегмента
через последовательный запуск ffmpeg создаёт {basename}-{NNN}.wav нужной
длины, начинающийся с нужного времени исходного mp3. Результат можно
передавать в pika_h3 как reference audio.

Использование:
    python /app/app/segmentation.py {name}

где {name} — имя папки в /projects.
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

# Корень проектов в контейнере (совпадает с монтированием /projects).
PROJECTS_DIR = Path("/projects")

# Заголовок тайминга сегмента: [HH:MM:SS.mmm - HH:MM:SS.mmm | …].
TIME_HEADER_RE = re.compile(
    r"\[(\d{2}):(\d{2}):(\d{2}\.\d{3})\s*-\s*"
    r"(\d{2}):(\d{2}):(\d{2}\.\d{3})\s*\|"
)

# Имя segment-файла: {basename}-NNN-segment.md.
SEGMENT_FILE_RE = re.compile(r"^(?P<basename>.+)-(?P<num>\d{3})-segment\.md$")


def parse_time_header(text: str) -> tuple[float, float]:
    """Первое совпадение тайминга [HH:MM:SS.mmm - HH:MM:SS.mmm | …]."""
    m = TIME_HEADER_RE.search(text)
    if not m:
        raise ValueError(
            "В тексте нет тайминга [HH:MM:SS.mmm - HH:MM:SS.mmm | …]."
        )
    h1, m1, s1, h2, m2, s2 = m.groups()
    to_sec = lambda h, m_, s: int(h) * 3600 + int(m_) * 60 + float(s)
    return (
        round(to_sec(h1, m1, s1), 3),
        round(to_sec(h2, m2, s2), 3),
    )


def find_mp3(project_dir: Path) -> Path:
    """Единственный mp3 в папке проекта."""
    mp3_files = sorted(project_dir.glob("*.mp3"))
    if not mp3_files:
        raise ValueError(f"В {project_dir} нет ни одного mp3-файла.")
    if len(mp3_files) > 1:
        names = ", ".join(p.name for p in mp3_files)
        raise ValueError(
            f"В {project_dir} несколько mp3-файлов ({names}); "
            "ожидался ровно один."
        )
    return mp3_files[0]


def find_segments(project_dir: Path, basename: str) -> list[tuple[int, Path]]:
    """Файлы {basename}-NNN-segment.md (без 000) с номерами, отсортированные."""
    segments: list[tuple[int, Path]] = []
    for path in project_dir.glob("*-segment.md"):
        m = SEGMENT_FILE_RE.match(path.name)
        if not m or m.group("basename") != basename:
            continue
        num = int(m.group("num"))
        if num == 0:  # общий обзор — не сегмент
            continue
        segments.append((num, path))
    segments.sort()
    if not segments:
        raise ValueError(
            f"В {project_dir} нет файлов вида {basename}-NNN-segment.md."
        )
    return segments


def cut_segment(mp3: Path, start: float, end: float, out: Path) -> None:
    """Один запуск ffmpeg: фрагмент mp3 [start, end) в wav."""
    duration = round(end - start, 3)
    if duration <= 0:
        raise ValueError(
            f"Некорректные границы {start}–{end}: длительность не положительна."
        )
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-ss", f"{start:.3f}",
        "-i", str(mp3),
        "-t", f"{duration:.3f}",
        "-vn",
        "-acodec", "pcm_s16le",
        str(out),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise ValueError(
            f"ffmpeg завершился с ошибкой для {out.name} "
            f"(код {result.returncode}): {result.stderr.strip()}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Сегментация mp3 по границам из *-segment.md."
    )
    parser.add_argument(
        "project",
        help="Имя папки проекта в /projects (например, borzov).",
    )
    args = parser.parse_args()

    try:
        project_dir = PROJECTS_DIR / args.project
        if not project_dir.is_dir():
            raise ValueError(f"Папка проекта не найдена: {project_dir}")

        mp3 = find_mp3(project_dir)
        basename = mp3.stem

        segments = find_segments(project_dir, basename)
        print(
            f"Проект: {project_dir}; источник: {mp3.name}; "
            f"сегментов: {len(segments)}"
        )

        for num, seg_path in segments:
            start, end = parse_time_header(seg_path.read_text(encoding="utf-8"))
            out = project_dir / f"{basename}-{num:03d}.wav"
            cut_segment(mp3, start, end, out)
            print(f"  {out.name}: {start:.3f}–{end:.3f} с")

        print(f"Готово: {len(segments)} wav-файлов в {project_dir}")
    except ValueError as e:
        print(f"Ошибка: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())