"""Финальный монтаж: {basename}-final.mp4 и {basename}.fcpxml.

Берёт {basename}.mp3 как звук таймлайна, кладёт видео из
{basename}-{N}.mp4 по таймингам из MD-файлов. Звук накладывается
один раз в конце.
"""

import subprocess
from fractions import Fraction
from pathlib import Path

from .fcpxml import make_fcpxml
from .fragments import read_timing
from .media import as_fraction, probe, probe_audio


def build_final(folder: Path, basename: str):
    """Создаёт {basename}-final.mp4 и {basename}.fcpxml из фрагментов."""

    # --- Находим все MP4 фрагменты (исключая silent, final, slideshow и video) ---
    mp4_files = sorted(
        p for p in folder.glob(f"{basename}-*.mp4")
        if not p.name.endswith("-silent.mp4")
        and not p.name.endswith("-final.mp4")
        and not p.name.endswith("-slideshow.mp4")
        and not p.name.endswith("-slideshow-subtitled.mp4")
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
        info = probe(mp4_path)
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
    md_times = []  # [(start, end), ...]
    for mp4_path in mp4_files:
        stem = mp4_path.stem
        md_candidates = [
            p for p in folder.glob("*.md")
            if p.name.startswith(stem + "-") and "prompt-video" in p.name
        ]
        if not md_candidates:
            raise RuntimeError(f"Не найден MD для {mp4_path.name}")

        md_times.append(read_timing(
            md_candidates[0].read_text(encoding="utf-8"),
            md_candidates[0].name,
        ))

    # --- Пробиваем MP3 для определения конца таймлайна ---
    mp3_dur, _ = probe_audio(mp3_path)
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

        print(f"  [{i + 1}/{len(mp4_files)}] {mp4_path.name} (video)")
        subprocess.run(cmd, check=True, capture_output=True, text=True)

        video_segments.append(out)

    # --- Добавляем padding перед сегментами для учёта offset ---
    padded_segments = []
    cumulative = Fraction(0)  # позиция в склейке после предыдущего сегмента

    for i, (seg_path, dur) in enumerate(zip(video_segments, segment_durations)):
        start_frac = as_fraction(segment_starts[i])
        seg_dur_frac = as_fraction(dur)

        # Фактическая длина видеофайла (не duration на timeline!)
        seg_info = probe(seg_path)
        actual_video_dur = float(seg_info.duration)

        pad_dur = float(start_frac - cumulative)

        if pad_dur > 0.01:
            # Добавляем чёрный экран в начало сегмента
            padded = folder / f"{basename}-{i+1:03d}-padded.mp4"
            cmd = [
                "ffmpeg", "-hide_banner", "-loglevel", "warning", "-y",
                "-f", "lavfi", "-i", f"color=c=black:s={width}x{height}:r={fps}:d={pad_dur}",
                "-i", str(seg_path),
                "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]",
                "-map", "[v]", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
                str(padded),
            ]
            print(f"  [{i+1}/{len(mp4_files)}] padding {pad_dur:.3f}s")
            subprocess.run(cmd, check=True, capture_output=True, text=True)
            padded_segments.append(padded)
            # Фактическая длина = padding + видео
            cumulative = start_frac + as_fraction(actual_video_dur)
        else:
            padded_segments.append(seg_path)
            cumulative += as_fraction(actual_video_dur)

    # --- Конкатенация видеосегментов с padding ---
    concat_file = folder / f"{basename}-concat.txt"
    concat_file.write_text(
        "".join(f"file '{p.resolve().as_posix()}'\n" for p in padded_segments),
        encoding="utf-8",
    )

    silent_mp4 = folder / f"{basename}-silent.mp4"

    print(f"\nСклейка видео: {silent_mp4.name}")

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
            str(silent_mp4),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    concat_file.unlink(missing_ok=True)
    print(f"  Готово: {silent_mp4.name}")

    # --- Удаляем промежуточные файлы ---
    for seg in video_segments:
        seg.unlink(missing_ok=True)
    for seg in padded_segments:
        if seg not in video_segments:
            seg.unlink(missing_ok=True)

    # --- Добавляем звук из MP3 ---
    print(f"\nДобавление аудио: {mp3_path.name}")

    output_mp4 = folder / f"{basename}-final.mp4"

    cmd = [
        "ffmpeg",
        "-hide_banner", "-loglevel", "warning", "-y",
        "-i", str(silent_mp4),
        "-i", str(mp3_path),
        "-c:v", "copy",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "48000",
        "-ac", "2",
        "-map", "0:v:0",
        "-map", "1:a:0",
        "-movflags", "+faststart",
        str(output_mp4),
    ]

    subprocess.run(cmd, check=True, capture_output=True, text=True)
    print(f"  Готово: {output_mp4.name}")

    # Удаляем немой вариант склейки
    silent_mp4.unlink(missing_ok=True)

    # --- Замеряем реальную длину final.mp4 ---
    final_info = probe(output_mp4)
    video_duration = final_info.duration

    # --- Создаём FCPXML ---
    fcpxml = folder / f"{basename}.fcpxml"
    fcpxml.write_text(
        make_fcpxml(mp4_files, segment_durations, segment_starts, mp3_path, basename, video_duration),
        encoding="utf-8",
        newline="\n",
    )
    print(f"  Готово: {fcpxml.name}")

    # --- Выводим монтажный лист ---
    offset = Fraction(0)
    print("\n=== МОНТАЖНЫЙ ЛИСТ ===")

    for i, (mp4_path, dur) in enumerate(zip(mp4_files, segment_durations), 1):
        end = offset + as_fraction(dur)
        file_dur = float(media_info[mp4_path].duration)
        print(
            f"{i:02d}. timeline "
            f"{float(offset):.3f}–{float(end):.3f}s | "
            f"source {basename}-{i:03d}.mp4 0-{file_dur:.3f}s"
        )
        offset = end

    print(f"\nFinal длительность: {float(offset):.3f} с")
    print(f"Final: {output_mp4}")
    print(f"FCPXML: {fcpxml}")
