#!/usr/bin/env python3
"""Оркестратор рендеринга: CLI и диспетчер режимов.

Логика каждого режима — в пакете renderlib (см. renderlib/__init__.py).
"""

import argparse
import sys
from pathlib import Path

# Ensure project root is on sys.path for the comfy package and renderlib.
_PKG = Path(__file__).resolve().parent
if str(_PKG) not in sys.path:
    sys.path.insert(0, str(_PKG))

from renderlib.character import run_character
from renderlib.control import get_controller
from renderlib.final import build_final
from renderlib.edit import run_edit
from renderlib.fragments import discover_characters, discover_fragments
from renderlib.slideshow import build_slideshow
from renderlib.image import run_image
from renderlib.video import VIDEO_ENGINES, run_video


def filter_segment(fragments: dict, segment: int | None) -> dict:
    """Оставляет в словаре фрагментов только указанный номер сегмента."""

    if segment is None:
        return fragments

    if segment not in fragments:
        raise RuntimeError(
            f"Сегмент {segment:03d} не найден: нет MD-файла для этого номера"
        )

    return {segment: fragments[segment]}


def run_all(folder, seed: int | None, engine: str, segment: int | None = None):
    """Полный цикл: персонажи (опционально) -> image -> video -> final."""

    # Персонажи — необязательный этап: если *-character-N.md нет,
    # генерация персонажей просто пропускается и all не прерывается.
    try:
        char_basename, characters = discover_characters(folder)
    except RuntimeError as exc:
        print(f"\nПерсонажи пропущены: {exc}")
    else:
        run_character(folder, char_basename, characters, seed=seed)

    # Image-фрагменты
    img_basename, img_fragments = discover_fragments(folder, "image")
    img_fragments = filter_segment(img_fragments, segment)
    run_image(folder, img_basename, img_fragments, seed=seed)

    controller = get_controller()
    if controller.stop_requested:
        print("\n[q] Выход: пропущены видео и монтаж")
        return

    # Video-фрагменты
    vid_basename, vid_fragments = discover_fragments(folder, "video")
    vid_fragments = filter_segment(vid_fragments, segment)
    run_video(folder, vid_basename, vid_fragments, seed=seed,
              engine=engine)

    if controller.stop_requested:
        print("\n[q] Выход: пропущен монтаж")
        return

    # Final-монтаж
    build_final(folder, img_basename)


def run_single(folder, mode: str, seed: int | None, engine: str,
               segment: int | None = None):
    """Один режим image|video: проверка нумерации и запуск."""

    basename, fragments = discover_fragments(folder, mode)
    fragments = filter_segment(fragments, segment)

    numbers = sorted(fragments)

    print(f"Folder:    {folder}")
    print(f"Basename:  {basename}")
    print(f"Mode:      {mode}")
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

    if mode == "image":
        run_image(folder, basename, fragments, seed=seed)
    else:
        run_video(folder, basename, fragments, seed=seed,
                  engine=engine)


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
        choices=["all", "image", "video", "final", "slideshow", "character", "edit"],
        default="all",
        help="Режим генерации: all (по умолчанию), image, video, final "
        "(монтаж из видеофрагментов), "
        "slideshow (слайдшоу из png поверх MP3, без генерации видео), "
        "character (изображения персонажей из *-character-N.md: "
        "начальный кадр, close look, виды сбоку и сзади) или edit "
        "(генерация кадров с персонажами через Qwen Image Edit по "
        "разделам Edit/Images в *-prompt-image.md; первое изображение "
        "— чёрная заглушка renderlib/black.png, запускается отдельно; "
        "активен, если есть картинка первого персонажа).",
    )

    parser.add_argument(
        "--segment",
        type=int,
        default=None,
        help="Номер сегмента для генерации (необязательно). Если задан, "
        "генерируется только этот сегмент. Имеет значение только в "
        "режимах all, image и video.",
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

    # Слушаем stdin на клавишу q (выход после текущего сегмента);
    # если stdin недоступен — кнопка просто отключается.
    get_controller().start()

    folder = args.folder.resolve()

    if not folder.is_dir():
        parser.error(f"Папка не найдена: {folder}")

    if args.mode == "final":
        basename, _ = discover_fragments(folder, "image")
        build_final(folder, basename)
        return

    if args.mode == "slideshow":
        slideshow_basename, slideshow_fragments = discover_fragments(
            folder, "image"
        )
        build_slideshow(folder, slideshow_basename, slideshow_fragments)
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
        # В режиме edit промпт предварительно улучшает TextGenerate
        # (prompt refine) — workflow switch=true.
        run_edit(folder, basename, fragments, seed=args.seed, refine=True)
        return

    if args.mode == "all":
        run_all(folder, seed=args.seed, engine=args.engine,
                segment=args.segment)
    elif args.mode in ("image", "video"):
        run_single(folder, args.mode, seed=args.seed, engine=args.engine,
                   segment=args.segment)
    else:
        # Режимы final/slideshow/character/edit обрабатываются выше.
        parser.error("Недостижимый режим")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        sys.exit(130)
    except Exception as exc:
        print(f"\nERROR: {exc}", file=sys.stderr)
        sys.exit(1)
