"""Генерация изображений персонажей через ComfyUI.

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

import re

from comfy import ComfyClient, QwenEditAdapter, QwenT2IAdapter

from .fragments import read_character_prompt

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


def run_character(folder, basename: str, characters: dict,
                  seed: int | None = None):
    """Генерирует изображения персонажей через ComfyUI."""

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
