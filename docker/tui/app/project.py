"""Анализ состояния проекта story2video: наличие артефактов и сводки.

Здесь живут чистые функции без зависимости от Textual: проверка файлов
проекта в /projects, строки таблицы состояния и список доступных
действий конвейера (кнопок).
"""

import re
from pathlib import Path

PROJECTS_DIR = Path("/projects")

# Тайминг в voice.md: [HH:MM:SS.mmm - HH:MM:SS.mmm]
TIME_RE = re.compile(r"\[(\d{2}:\d{2}:\d{2}\.\d{3})\s*-\s*(\d{2}:\d{2}:\d{2}\.\d{3})\]")
# Номера сегментов: {basename}-NNN-...
SEGMENT_RE = re.compile(r"-(\d{3})-(?:segment|prompt-image|prompt-video)\.md$")

# Статусные маркеры (Rich-разметка)
OK = "[green]✔[/green]"
FAIL = "[red]✘[/red]"


def voice_summary(path: Path) -> str:
    """Краткая сводка по voice.md: число строк и начальный/конечный тайминг."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        return f"{FAIL} ошибка чтения: {exc}"
    times = [m for line in lines if (m := TIME_RE.search(line))]
    if not times:
        return f"{FAIL} нет таймингов"
    start = times[0].group(1)
    end = times[-1].group(2)
    return f"{OK} {len(lines)} строк, {start} – {end}"


def music_struct_summary(path: Path) -> str:
    """Краткая сводка по music/struct/{name}.json: bpm, длительность, сегменты."""
    import json

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return f"{FAIL} ошибка чтения: {exc}"
    if not isinstance(data, dict):
        return f"{FAIL} неожиданный формат"

    bpm = data.get("bpm")
    segments = data.get("segments") or []
    duration = max((float(s.get("end", 0)) for s in segments if isinstance(s, dict)), default=0)

    parts = [f"{OK} bpm: {bpm if bpm is not None else '—'}"]
    if duration:
        minutes, seconds = divmod(int(duration), 60)
        parts.append(f"{minutes}:{seconds:02d}")
    parts.append(f"сегментов: {len(segments)}")
    return ", ".join(parts)


def analyze_project(base: Path) -> dict:
    """Собрать состояние проекта: наличие артефактов и недостающие файлы."""
    name = base.name

    def has(rel: str) -> bool:
        return (base / rel).exists()

    # Номера сегментов из файлов описаний {name}-NNN-segment.md (без 000)
    seg_nums = sorted(
        m.group(1)
        for f in base.glob(f"{name}-*-segment.md")
        if (m := SEGMENT_RE.search(f.name)) and m.group(1) != "000"
    )

    # Промпты сцен: для каждого сегмента нужны prompt-image и prompt-video
    missing_prompts = sum(
        1
        for n in seg_nums
        if not (has(f"{name}-{n}-prompt-image.md") and has(f"{name}-{n}-prompt-video.md"))
    )

    # Рендер: для каждого сегмента нужны png и mp4
    missing_render = sum(
        1
        for n in seg_nums
        if not (has(f"{name}-{n}.png") and has(f"{name}-{n}.mp4"))
    )

    # Аудиофрагменты сегментов (segmentation.py): для каждого сегмента свой wav
    missing_wav = sum(1 for n in seg_nums if not has(f"{name}-{n}.wav"))

    return {
        "name": name,
        "audio": has(f"{name}.mp3"),
        "struct": has(f"music/struct/{name}.json"),
        "vocals": has(f"music/demix/htdemucs/{name}/vocals.wav"),
        "voice": has(f"{name}-voice.md"),
        "prompt": has(f"{name}-prompt.md"),
        "style": has(f"{name}-style.md"),
        "overview": has(f"{name}-000-segment.md"),
        "seg_count": len(seg_nums),
        "missing_prompts": missing_prompts,
        "missing_render": missing_render,
        "missing_wav": missing_wav,
        "draft": has(f"{name}-draft.mp4"),
        "fcpxml": has(f"{name}.fcpxml"),
    }


def build_rows(state: dict) -> list[tuple[str, str]]:
    """Строки таблицы состояния проекта: (раздел, статус)."""
    name = state["name"]
    base = PROJECTS_DIR / name

    # 0 сегментов — всегда красный: проверять нечего
    if state["seg_count"] == 0:
        prompts_status = f"{FAIL} 0 сегмент(ов)"
        render_status = f"{FAIL} 0 сегмент(ов)"
        wav_status = f"{FAIL} 0 сегмент(ов)"
    else:
        prompts_status = (
            f"{OK} {state['seg_count']} сегмент(ов)" if state["missing_prompts"] == 0
            else f"{FAIL} нет у {state['missing_prompts']} сегмент(ов)"
        )
        render_status = (
            f"{OK} {state['seg_count']} сегмент(ов)" if state["missing_render"] == 0
            else f"{FAIL} нет у {state['missing_render']} сегмент(ов)"
        )
        wav_status = (
            f"{OK} {state['seg_count']} сегмент(ов)" if state["missing_wav"] == 0
            else f"{FAIL} нет у {state['missing_wav']} сегмент(ов)"
        )

    return [
        ("Входное аудио", f"{OK} {name}.mp3" if state["audio"] else f"{FAIL} {name}.mp3"),
        (
            "Структура музыки",
            music_struct_summary(base / "music/struct" / f"{name}.json")
            if state["struct"]
            else f"{FAIL} music/struct/{name}.json",
        ),
        (
            "Вокальная дорожка",
            f"{OK} vocals.wav"
            if state["vocals"]
            else f"{FAIL} music/demix/htdemucs/{name}/vocals.wav",
        ),
        (
            "Транскрипция",
            voice_summary(base / f"{name}-voice.md") if state["voice"] else f"{FAIL} {name}-voice.md",
        ),
        (
            "Системный промпт",
            f"{OK} {name}-prompt.md" if state["prompt"] else f"{FAIL} {name}-prompt.md",
        ),
        (
            "Обзор сегментов",
            f"{OK} {name}-000-segment.md" if state["overview"] else f"{FAIL} {name}-000-segment.md",
        ),
        (
            "Описание сегментов",
            f"{OK} {state['seg_count']} шт." if state["seg_count"] else f"{FAIL} 0 шт.",
        ),
        (
            "Стилизация ролика",
            # Необязательный артефакт: отсутствие — не ошибка
            f"{OK} {name}-style.md" if state["style"] else "[dim]не задана[/dim]",
        ),
        ("Промпты сцен", prompts_status),
        ("Рендер (png+mp4)", render_status),
        ("Аудио сегментов (wav)", wav_status),
        (
            "Черновик",
            f"{OK} {name}-draft.mp4" if state["draft"] else f"{FAIL} {name}-draft.mp4",
        ),
        (
            "FCPXML",
            f"{OK} {name}.fcpxml" if state["fcpxml"] else f"{FAIL} {name}.fcpxml",
        ),
    ]


def pipeline_buttons(state: dict) -> list[tuple[str, str]]:
    """Кнопки доступных действий этапа конвейера: (id, надпись).

    Кнопка появляется, если prerequisites этапа есть, а результат — нет.
    """
    buttons: list[tuple[str, str]] = []

    # Анализ музыки: есть аудио, но нет структуры или вокальной дорожки
    if state["audio"] and not (state["struct"] and state["vocals"]):
        buttons.append(("music", "Анализ\nМузыки"))
    # Транскрипция: есть аудио, но нет voice.md
    if state["audio"] and not state["voice"]:
        buttons.append(("voice", "Транскрипция"))
    # Сегментация: есть транскрипция, но нет промпта/обзора/описаний сегментов
    if state["voice"] and not (state["prompt"] and state["overview"] and state["seg_count"]):
        buttons.append(("segment", "Сегментация"))
    # Промпты: есть обзор и описания сегментов, но нет промптов сцен
    if state["overview"] and state["seg_count"] and state["missing_prompts"]:
        buttons.append(("prompts", "Промпты"))
    # Рендер: есть промпты сцен, но нет полного рендера
    if state["seg_count"] and state["missing_prompts"] == 0 and state["missing_render"]:
        buttons.append(("render", "Рендер"))
    # Сборка: есть рендер и аудио, но нет черновика или FCPXML
    if (
        state["audio"]
        and state["seg_count"]
        and state["missing_render"] == 0
        and not (state["draft"] and state["fcpxml"])
    ):
        buttons.append(("assemble", "Сборка"))

    return buttons