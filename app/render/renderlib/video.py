"""Генерация видеофрагментов через ComfyUI (LTX i2v / Pika H3 ref2va)."""

from comfy import (
    ComfyClient,
    LTXI2VAdapter,
    PikaH3Ref2VAAdapter,
)

from .control import get_controller
from .fragments import read_prompt, read_timing
from .media import probe_audio

# LTX генерирует видео чуть короче запрошенной длительности, поэтому
# всегда запрашиваем с запасом. Излишек подрезается на этапе final
# по таймингам таймлайна (renderlib.final).
DURATION_MARGIN = 0.25

# Движок генерации видео: LTX i2v (по умолчанию) или Pika H3 (ref2va).
VIDEO_ENGINES = ("ltx", "pika")

# Дополнение к видео-промпту для Pika H3: статическая часть о том,
# что кадр — первый; аудио-часть добавляется динамически, если
# сегментный wav найден на диске. Референсы адресуются по имени
# (@Image1 / @Audio1) — иначе модель не понимает, о каком изображении
# и звуке речь.
PIKA_PROMPT_FIRST_FRAME = (
    "The image @Image1 is the first frame of this shot: the video must "
    "begin exactly from this frame and continue its motion naturally."
)
PIKA_PROMPT_AUDIO = (
    " The audio @Audio1 is a segment of the soundtrack for this "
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


def run_video(folder, basename: str, fragments: dict,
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
        md_times = []
        numbers = sorted(fragments)
        for number in numbers:
            md_path = fragments[number]
            md_times.append(read_timing(
                md_path.read_text(encoding="utf-8"), md_path.name
            ))

        # --- Пробиваем MP3 для определения конца таймлайна ---
        mp3_path = folder / f"{basename}.mp3"
        if not mp3_path.is_file():
            raise RuntimeError(f"Не найден файл: {mp3_path}")
        mp3_dur, _ = probe_audio(mp3_path)
        mp3_duration = float(mp3_dur)

        # --- Вычисляем точки разрыва и длительности ---
        num_segments = len(numbers)
        padding_frames = 2
        fps = 24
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

        controller = get_controller()

        for idx, number in enumerate(numbers):
            # Кооперативная остановка по клавише q: текущий сегмент
            # уже дорендерен, прерываемся перед следующим.
            if controller.stop_requested:
                print("\n[q] Выход: остановка по запросу")
                break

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
            # подрезаны под таймлайн в final; Pika запрашиваем без запаса.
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
