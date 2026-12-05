#!/usr/bin/env python3
"""voice.py — транскрипция аудио из MP4 через faster-whisper, вывод в MD."""

import argparse
import os
import sys

from faster_whisper import WhisperModel


def seconds_to_timestamp(seconds: float) -> str:
    """Конвертирует секунды в формат ЧЧ:ММ:СС.мс."""
    milliseconds = round(seconds * 1000)
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, ms = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{ms:03d}"


def main():
    parser = argparse.ArgumentParser(
        description="Транскрипция аудио из MP4-файла с таймкодами (вывод в MD)."
    )
    parser.add_argument("file", help="Путь к MP4-файлу")
    args = parser.parse_args()

    audio_path = os.path.abspath(args.file)

    if not os.path.isfile(audio_path):
        print(f"Ошибка: файл не найден — {audio_path}", file=sys.stderr)
        sys.exit(1)

    basename = os.path.splitext(os.path.basename(audio_path))[0]
    output_path = os.path.join(os.path.dirname(audio_path), f"{basename}-voice.md")

    print(f"Файл: {audio_path}")
    print(f"Модель: large-v3-turbo (CPU, int8)")
    print()

    model = WhisperModel(
        "/app/models/large-v3-turbo",
        device="cpu",
        compute_type="int8",
        cpu_threads=8,
        num_workers=1,
    )

    segments, info = model.transcribe(
        audio_path,
        language="ru",
        beam_size=5,
        vad_filter=True,
        word_timestamps=False,
        condition_on_previous_text=True,
    )

    segments = list(segments)
    lines = []
    for segment in segments:
        start_ts = seconds_to_timestamp(segment.start)
        end_ts = seconds_to_timestamp(segment.end)
        text = segment.text.strip().replace("\n", " ")
        lines.append(f"[{start_ts} - {end_ts}] {text}")

    md_text = "\n".join(lines) + "\n" if lines else ""

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(md_text)

    print(f"Готово! Сегментов: {len(segments)}")
    print(f"Результат: {output_path}")


if __name__ == "__main__":
    main()
