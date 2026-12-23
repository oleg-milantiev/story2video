"""Редактирование кадров с персонажами через Qwen Image Edit.

Сканирует все {basename}-{NNN}-prompt-image.md. Если в файле есть
раздел «Edit — Qwen Image Edit» — запускает генерацию кадра:
ПЕРВЫМ изображением всегда идёт чёрная заглушка
renderlib/black.png (<image_1>), далее — png-образы персонажей из
раздела «Images» (может быть пустым — тогда в запрос идёт только
заглушка). Результат сохраняется в {basename}-{NNN}-edit.png и
заливается в comfy/input — режим video использует его как первый
кадр.

Режим запускается отдельно (не после --mode image): исходный кадр
{basename}-{NNN}.png не используется, сцена описывается в промпте
edit целиком.
"""

import re
from pathlib import Path

from comfy import ComfyClient, QwenEditAdapter

# Чёрная заглушка — первое изображение (<image_1>) запроса edit.
BLACK_IMAGE = Path(__file__).resolve().parent / "black.png"

# Регулярки разбора разделов «Edit»/«Images» в *-prompt-image.md.
EDIT_SECTION_RE = re.compile(
    r"##\s*Edit\s*[—-]\s*Qwen Image Edit\s*\n(.*?)(?=\n## |\Z)",
    re.DOTALL,
)
IMAGES_SECTION_RE = re.compile(
    r"##\s*Images\s*\n(.*?)(?=\n## |\Z)",
    re.DOTALL,
)
IMAGE_REF_RE = re.compile(
    r"\{\s*image:\s*(?P<image>\d+)\s*,\s*person:\s*(?P<person>\d+)"
    r"\s*,\s*look:\s*(?P<look>\w+)\s*\}"
)


def read_edit_sections(path):
    """Раздел «Edit — Qwen Image Edit» и список «Images» из MD-файла кадра.

    Возвращает (edit_prompt, images) — текст промпта генерации кадра
    и список {image, person, look}; images может быть пустым
    (персонажей в кадре нет). Если раздела Edit нет или он пуст —
    (None, None).
    """
    content = path.read_text(encoding="utf-8")
    edit_match = EDIT_SECTION_RE.search(content)
    if not edit_match:
        return None, None
    edit_prompt = edit_match.group(1).strip()
    images = []
    images_match = IMAGES_SECTION_RE.search(content)
    if images_match:
        images = [
            {
                "image": int(m.group("image")),
                "person": int(m.group("person")),
                "look": m.group("look"),
            }
            for m in IMAGE_REF_RE.finditer(images_match.group(1))
        ]
    if not edit_prompt:
        return None, None
    return edit_prompt, images


def run_edit(folder, basename: str, fragments: dict,
             seed: int | None = None, refine: bool = False):
    """Редактирование кадров с персонажами через Qwen Image Edit.

    Режим активен, только если существует картинка хотя бы одного
    (первого) персонажа: {basename}-character-1.png.
    """
    first_character_png = folder / f"{basename}-character-1.png"
    if not first_character_png.is_file():
        raise RuntimeError(
            f"Режим edit недоступен: нет изображения первого персонажа "
            f"{first_character_png.name}. Сначала запусти --mode character."
        )

    # Образы персонажей: person -> look -> путь. Адаптер edit сам
    # загружает каждый png в comfy/input при вызове — ручная загрузка
    # не нужна.
    looks_by_person: dict[int, dict[str, object]] = {}
    for png_path in sorted(folder.glob(f"{basename}-character-*.png")):
        m = re.match(
            rf"^{re.escape(basename)}-character-(?P<person>\d+)"
            rf"(?P<suffix>-close|-side|-back)?\.png$",
            png_path.name,
        )
        if not m:
            continue
        person = int(m.group("person"))
        look = {
            "": "front", "-close": "close",
            "-side": "side", "-back": "back",
        }[m.group("suffix") or ""]
        looks_by_person.setdefault(person, {})[look] = png_path

    client = ComfyClient()
    edit_adapter = QwenEditAdapter()

    try:
        print(f"\nEditing frames: {basename}")

        generated = 0
        skipped = 0
        no_edit = 0

        for number in sorted(fragments):
            md_path = fragments[number]
            edit_path = folder / f"{basename}-{number:03d}-edit.png"

            edit_prompt, images = read_edit_sections(md_path)
            if edit_prompt is None:
                no_edit += 1
                continue

            if edit_path.exists():
                print(f"[{number:03d}] SKIP: {edit_path.name} уже существует")
                skipped += 1
                continue

            if not BLACK_IMAGE.is_file():
                raise RuntimeError(
                    f"Не найдена чёрная заглушка: {BLACK_IMAGE}"
                )

            # Линейная логика: <image_1> — чёрная заглушка
            # renderlib/black.png, N-й элемент массива Images — это
            # <image_{N+1}> (png персонажа person в ракурсе look).
            # Порядок элементов массива и есть порядок изображений,
            # подаваемых в edit. Исходный кадр {basename}-{NNN}.png не
            # используется — edit запускается отдельно от mode image.
            input_images = [BLACK_IMAGE]
            for item in images:
                person = item["person"]
                look = item["look"]
                if person not in looks_by_person:
                    raise RuntimeError(
                        f"[{number:03d}] В Images указан персонаж {person}, "
                        f"но его образов нет в {folder}."
                    )
                if look not in looks_by_person[person]:
                    available = ", ".join(sorted(looks_by_person[person]))
                    raise RuntimeError(
                        f"[{number:03d}] У персонажа {person} нет образа "
                        f"{look!r} (доступны: {available})."
                    )
                input_images.append(looks_by_person[person][look])

            n_images = len(input_images)
            word = "изображение" if n_images == 1 else "изображений"
            print(
                f"[{number:03d}] Генерация кадра: "
                f"{n_images} {word} -> {edit_path.name}"
            )
            result = edit_adapter.generate(
                prompt=edit_prompt,
                images=[str(p) for p in input_images],
                client=client,
                seed=seed,
                output_path=str(edit_path),
                refine=refine,
            )
            print(f"  OK: {edit_path.name} ({result.size_bytes} bytes)")
            generated += 1

        print(
            f"\nAll edits generated: {generated}, skipped: {skipped}, "
            f"без разделов Edit: {no_edit}"
        )
    finally:
        client.close()
