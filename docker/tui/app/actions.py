"""Обработчики действий конвейера для кнопок TUI.

Реестр ACTION_HANDLERS: id кнопки -> ActionHandler (надпись + построение
команды). Сюда добавляются реакции на остальные кнопки (music, voice,
prompts, render, assemble) по мере реализации; у реализованных —
build_command, у остальных обработчика нет.
"""

from dataclasses import dataclass
from typing import Callable

from project import PROJECTS_DIR


@dataclass
class ActionHandler:
    """Обработчик действия конвейера: надпись и построение команды.

    build_command(state) -> список аргументов команды, строку (для sh -c,
    поддерживает &&) или None, если условия не выполнены / действие
    ещё не реализовано.
    """

    label: str
    build_command: Callable[[dict], list[str] | str | None]


def build_segment_command(state: dict) -> list[str] | None:
    """Команда сегментации: plan_music.py (есть анализ музыки) или plan_voice.py."""
    if not state["voice"]:
        return None
    name = state["name"]
    if state["struct"]:
        # music2video: есть структура музыки — промпт с музыкальным анализом
        return [
            "docker", "compose", "run", "--rm", "prompt",
            "python", "/app/plan_music.py",
            f"/projects/{name}/music/struct/{name}.json",
            "-o", f"/projects/{name}/{name}-prompt.md",
            "--voice", f"/projects/{name}/{name}-voice.md",
        ]
    # story2video: анализа музыки нет — только озвучка
    return [
        "docker", "compose", "run", "--rm", "prompt",
        "python", "/app/plan_voice.py",
        f"/projects/{name}/{name}-voice.md",
        "-o", f"/projects/{name}/{name}-prompt.md",
    ]


def build_music_command(state: dict) -> list[str] | None:
    """Команда анализа музыки: allin1 (структура + демикс с сохранением.

    Нужено входное аудио.
    """
    if not state["audio"]:
        return None
    name = state["name"]
    return [
        "docker", "compose", "run", "--rm", "music",
        "allin1", f"/projects/{name}/{name}.mp3",
        "--out-dir", f"/projects/{name}/music/struct",
        "--keep-byproducts",
        "--demix-dir", f"/projects/{name}/music/demix",
    ]


def build_prompts_command(state: dict) -> list[str] | None:
    """Команда генерации промптов сцен: visualize.py (без ветвления).

    Нужны системный промпт, обзор сегментов и описания сегментов.
    Если в проекте есть артефакт стилизации {name}-style.md (его
    создаёт диалог TUI), добавляется --style.
    """
    if not (state["prompt"] and state["overview"] and state["seg_count"]):
        return None
    name = state["name"]
    command = [
        "docker", "compose", "run", "--rm", "prompt",
        "python", "/app/visualize.py", f"/projects/{name}",
        "--prompt", f"/projects/{name}/{name}-prompt.md",
    ]
    style_path = PROJECTS_DIR / name / f"{name}-style.md"
    if style_path.is_file():
        command += ["--style", f"/projects/{name}/{name}-style.md"]
    return command


def build_voice_command(state: dict) -> list[str] | str | None:
    """Команда транскрипции: от вокальной дорожки или от исходного аудио.

    Если есть демикс (vocals.wav) — транскрибируем вокал и перекладываем
    результат ({basename}-voice.md рядом с входным файлом) в корень проекта;
    иначе транскрибируем mp3 (результат сразу {name}-voice.md в корне).
    """
    if not (state["vocals"] or state["audio"]):
        return None
    name = state["name"]
    if state["vocals"]:
        # внутри контейнера tui /projects — тот же bind-mount, что и на хосте
        return (
            f"docker compose run --rm voice /projects/{name}/music/demix/htdemucs/{name}/vocals.wav"
            f" && mv /projects/{name}/music/demix/htdemucs/{name}/vocals-voice.md"
            f" /projects/{name}/{name}-voice.md"
        )
    return [
        "docker", "compose", "run", "--rm", "voice", f"/projects/{name}/{name}.mp3",
    ]


def build_render_command(state: dict) -> list[str] | None:
    """Команда рендера: render.py по папке проекта (без ветвления).

    Нужны описания сегментов и промпты сцен для всех сегментов.
    """
    if not (state["seg_count"] and state["missing_prompts"] == 0):
        return None
    name = state["name"]
    return [
        "docker", "compose", "run", "--rm", "render", f"/projects/{name}",
    ]


def build_assemble_command(state: dict) -> list[str] | None:
    """Команда сборки: render.py в режиме draft (только монтаж).

    Нужны полный рендер сегментов и аудио (звук таймлайна берётся из mp3).
    """
    if not (state["audio"] and state["seg_count"] and state["missing_render"] == 0):
        return None
    name = state["name"]
    return [
        "docker", "compose", "run", "--rm", "render", f"/projects/{name}", "--mode", "draft",
    ]


# Действия, требующие доступности LLM: при клике без доступного
# эндпоинта запуск не выполняется (кнопка при этом остаётся активной)
LLM_ACTIONS: set[str] = {"segment", "prompts"}

# Действия, требующие доступности ComfyUI (генерация png/mp4)
COMFY_ACTIONS: set[str] = {"render"}

ACTION_HANDLERS: dict[str, ActionHandler] = {
    "music": ActionHandler(label="Анализ\nМузыки", build_command=build_music_command),
    "voice": ActionHandler(label="Транскрипция", build_command=build_voice_command),
    "segment": ActionHandler(label="Сегментация", build_command=build_segment_command),
    "prompts": ActionHandler(label="Промпты", build_command=build_prompts_command),
    "render": ActionHandler(label="Рендер", build_command=build_render_command),
    "assemble": ActionHandler(label="Сборка", build_command=build_assemble_command),
}


def project_dir(name: str):
    """Каталог проекта на диске (для analyze_project в обработчиках)."""
    return PROJECTS_DIR / name