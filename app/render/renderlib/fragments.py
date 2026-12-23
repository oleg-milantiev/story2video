"""Разбор MD-фрагментов: промпты, тайминги, поиск файлов проекта.

Имена файлов:
    {basename}-{num}-prompt-image.md
    {basename}-{num}-prompt-video.md
    {basename}-character-{N}.md  (описание персонажа)
"""

import re
from pathlib import Path

FILE_RE = re.compile(
    r"^(?P<basename>.+)-(?P<num>\d{3})-prompt-(?P<mode>image|video)\.md$"
)

# Файл описания персонажа: {basename}-character-{N}.md
CHARACTER_FILE_RE = re.compile(
    r"^(?P<basename>.+)-character-(?P<num>\d+)\.md$"
)

# Тайминг в секции «## Time» (*-segment.md, *-prompt-video.md):
# [HH:MM:SS.mmm - HH:MM:SS.mmm | …] — первое скобочное совпадение.
TIMING_RE = re.compile(
    r"\[(\d{2}:\d{2}:\d{2}\.\d{3})\s*-\s*"
    r"(\d{2}:\d{2}:\d{2}\.\d{3})\s*\|\s*",
)


def timestamp_to_seconds(timestamp: str) -> float:
    """Таймкод HH:MM:SS.mmm -> секунды."""
    h, m, rest = timestamp.split(":")
    s, ms = rest.split(".")
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def read_timing(text: str, source_name: str) -> tuple[float, float]:
    """Первое совпадение TIMING_RE в тексте MD-файла -> (start, end)."""
    match = TIMING_RE.search(text)
    if not match:
        raise ValueError(f"Не найден тайминг в {source_name}")
    start = timestamp_to_seconds(match.group(1))
    end = timestamp_to_seconds(match.group(2))
    return start, end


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


def read_character_prompt(path: Path) -> str:
    """Английский промпт для Qwen Image из раздела «Image Prompt»
    файла описания персонажа."""
    content = path.read_text(encoding="utf-8")
    match = re.search(
        r"##\s*Image\s+Prompt\s*\n(.*?)(?=\n## |\Z)",
        content,
        re.DOTALL | re.IGNORECASE,
    )
    if not match:
        raise ValueError(
            f"Не найден раздел «Image Prompt» в {path.name}"
        )
    prompt = match.group(1).strip()
    if not prompt:
        raise ValueError(f"Пустой промпт в {path.name}")
    return prompt


def discover_characters(folder: Path):
    """Находит все {basename}-character-{N}.md и группирует по basename.

    Возвращает basename и словарь {номер: путь}. Нумерация N — целое
    число (не три цифры, в отличие от сегментов).
    """
    characters: dict[str, dict[int, Path]] = {}

    for path in folder.glob("*.md"):
        match = CHARACTER_FILE_RE.match(path.name)
        if not match:
            continue
        basename = match.group("basename")
        number = int(match.group("num"))
        characters.setdefault(basename, {})[number] = path

    if not characters:
        raise RuntimeError(
            f"Не найдены файлы *-character-N.md в {folder}. "
            "Сначала запусти characters.py."
        )

    if len(characters) > 1:
        names = ", ".join(sorted(characters))
        raise RuntimeError(
            f"В папке обнаружено несколько basename: {names}. "
            "Используй отдельную папку для каждого ролика."
        )

    basename = next(iter(characters))
    return basename, characters[basename]
