"""Генерация кадров сцен через Qwen Image (text-to-image)."""

from comfy import ComfyClient, QwenT2IAdapter

from .control import get_controller
from .fragments import read_prompt


def run_image(folder, basename: str, fragments: dict, seed: int | None = None):
    """Генерирует изображения для всех фрагментов через ComfyUI."""

    client = ComfyClient()
    adapter = QwenT2IAdapter()

    try:
        print(f"\nGenerating images: {basename}")
        print(f"Fragments: {len(fragments)}\n")

        generated = 0
        skipped = 0

        controller = get_controller()

        for number in sorted(fragments):
            # Кооперативная остановка по клавише q: текущий сегмент
            # уже дорендерен, прерываемся перед следующим.
            if controller.stop_requested:
                print("\n[q] Выход: остановка по запросу")
                break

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
