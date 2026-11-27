
#!/usr/bin/env python3

import argparse
import re
import subprocess
import sys
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent

IMAGE_SCRIPT = SCRIPT_DIR / "comfy.image.py"
UPLOAD_SCRIPT = SCRIPT_DIR / "comfy.upload.py"
VIDEO_SCRIPT = SCRIPT_DIR / "comfy.video.py"

# Имена файлов:
# {basename}-{num}-prompt-image.md
# {basename}-{num}-prompt-video.md

FILE_RE = re.compile(
    r"^(?P<basename>.+)-(?P<num>\d{3})-prompt-(?P<mode>image|video)\.md$"
)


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


def run_image(folder: Path, basename: str, fragments: dict):
    """Генерирует изображения для всех фрагментов через ComfyUI."""

    if not IMAGE_SCRIPT.is_file():
        raise FileNotFoundError(
            f"Не найден скрипт генерации изображений: {IMAGE_SCRIPT}"
        )

    print(f"\nGenerating images: {basename}")
    print(f"Fragments: {len(fragments)}\n")

    for number in sorted(fragments):
        md_path = fragments[number]
        image_name = f"{basename}-{number:03d}.png"

        prompt = read_prompt(md_path, "image")

        print(f"[{number:03d}] Generating {image_name}")

        # Не допускаем повторную генерацию, если файл уже лежит
        # в рабочей папке.
        image_path = folder / image_name
        if image_path.exists():
            raise FileExistsError(
                f"Файл уже существует: {image_path}"
            )

        # Передаём имя файла и промпт.
        # Изображение сохраняется непосредственно на стороне ComfyUI.
        subprocess.run(
            [sys.executable, str(IMAGE_SCRIPT), image_name, prompt],
            cwd=folder,
            check=True,
        )

        # Загружаем сгенерированный файл в ComfyUI input/
        subprocess.run(
            [sys.executable, str(UPLOAD_SCRIPT), image_name],
            cwd=folder,
            check=True,
        )

        print(f"  OK: {image_name} → ComfyUI")

    print(f"\nAll images generated: {len(fragments)}")


def run_video(folder: Path, basename: str, fragments: dict):
    """Генерирует видео для всех фрагментов."""

    if not VIDEO_SCRIPT.is_file():
        raise FileNotFoundError(
            f"Не найден скрипт генерации видео: {VIDEO_SCRIPT}"
        )

    print(f"\nGenerating videos: {basename}")
    print(f"Fragments: {len(fragments)}\n")

    for number in sorted(fragments):
        md_path = fragments[number]
        image_name = f"{basename}-{number:03d}.png"

        content = md_path.read_text(encoding="utf-8")

        # Извлекаем длительность из временного диапазона.
        timing = re.search(
            r"\[(\d{2}:\d{2}:\d{2}\.\d{3})\s*-\s*"
            r"(\d{2}:\d{2}:\d{2}\.\d{3})\s*\|\s*"
            r"(\d+(?:\.\d+)?)\s*sec\]",
            content,
        )

        if not timing:
            raise ValueError(
                f"Не найден тайминг в {md_path.name}"
            )

        start, end, duration_text = timing.groups()

        duration = float(duration_text)

        # Проверяем соответствие указанной длительности
        # реальной разнице временных меток.
        def to_seconds(timestamp):
            h, m, rest = timestamp.split(":")
            s, ms = rest.split(".")
            return (
                int(h) * 3600
                + int(m) * 60
                + int(s)
                + int(ms) / 1000
            )

        actual_duration = to_seconds(end) - to_seconds(start)

        if abs(actual_duration - duration) > 0.002:
            raise ValueError(
                f"Несовпадение длительности в {md_path.name}: "
                f"{duration} vs {actual_duration:.3f}"
            )

        prompt = read_prompt(md_path, "video")

        print(
            f"[{number:03d}] {image_name} "
            f"({duration:.3f} sec)"
        )

        subprocess.run(
            [
                sys.executable,
                str(VIDEO_SCRIPT),
                f"{duration:.3f}",
                image_name,
                prompt,
            ],
            cwd=folder,
            check=True,
        )

    print(f"\nAll videos generated: {len(fragments)}")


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
        "mode",
        choices=["all", "image", "video"],
        default="all",
        nargs="?",
        help="Режим генерации: all (по умолчанию), image или video.",
    )

    args = parser.parse_args()

    folder = args.folder.resolve()

    if not folder.is_dir():
        parser.error(f"Папка не найдена: {folder}")

    if args.mode == "all":
        # Image-фрагменты
        img_basename, img_fragments = discover_fragments(
            folder, "image"
        )
        run_image(folder, img_basename, img_fragments)

        # Video-фрагменты
        vid_basename, vid_fragments = discover_fragments(
            folder, "video"
        )
        run_video(folder, vid_basename, vid_fragments)

        # Draft (заглушка)
        print("\n[Draft] пропуск")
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
            run_image(folder, basename, fragments)
        else:
            run_video(folder, basename, fragments)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        sys.exit(130)
    except Exception as exc:
        print(f"\nERROR: {exc}", file=sys.stderr)
        sys.exit(1)
