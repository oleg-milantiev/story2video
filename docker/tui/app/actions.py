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

    build_command(state) -> список аргументов команды или None,
    если условия не выполнены / действие ещё не реализовано.
    """

    label: str
    build_command: Callable[[dict], list[str] | None]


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


def build_prompts_command(state: dict) -> list[str] | None:
    """Команда генерации промптов сцен: visualize.py (без ветвления).

    Нужны системный промпт, обзор сегментов и описания сегментов.
    """
    if not (state["prompt"] and state["overview"] and state["seg_count"]):
        return None
    name = state["name"]
    return [
        "docker", "compose", "run", "--rm", "prompt",
        "python", "/app/visualize.py", f"/projects/{name}",
        "--prompt", f"/projects/{name}/{name}-prompt.md",
    ]


ACTION_HANDLERS: dict[str, ActionHandler] = {
    "segment": ActionHandler(label="Сегментация", build_command=build_segment_command),
    "prompts": ActionHandler(label="Промпты", build_command=build_prompts_command),
}


def project_dir(name: str):
    """Каталог проекта на диске (для analyze_project в обработчиках)."""
    return PROJECTS_DIR / name