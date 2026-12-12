"""TUI story2video: список проектов и состояние их файлов.

Слева — список папок-проектов в /projects, справа — таблица
артефактов проекта (аудио, транскрипция, промпты, сегменты, рендер).
Выход — Ctrl+Q.
"""

import asyncio
import os
import re
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import requests
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, DataTable, Footer, Header, Label, ListItem, ListView

PROJECTS_DIR = Path("/projects")

# Эндпоинты внешних сервисов (из .env): LLM — OpenAI-совместимый, Comfy — ComfyUI
COMFY_URL = os.environ.get("COMFY_URL", "").rstrip("/")
OPENAI_BASE_URL = os.environ.get("OPENAI_BASE_URL", "").rstrip("/")
# Интервал автообновления статуса сервисов, секунд
SERVICE_CHECK_INTERVAL = 30
SERVICE_TIMEOUT = 3

# Тайминг в voice.md: [HH:MM:SS.mmm - HH:MM:SS.mmm]
TIME_RE = re.compile(r"\[(\d{2}:\d{2}:\d{2}\.\d{3})\s*-\s*(\d{2}:\d{2}:\d{2}\.\d{3})\]")
# Номера сегментов: {basename}-NNN-...
SEGMENT_RE = re.compile(r"-(\d{3})-(?:segment|prompt-image|prompt-video)\.md$")
RENDER_RE = re.compile(r"-(\d{3})\.(?:png|mp4)$")

OK = "[green]✔[/green]"
FAIL = "[red]✘[/red]"

# Корень репозитория на хосте (выставляет run.sh через S2V_ROOT):
# он же смонтирован в контейнер по тому же пути — там лежит
# docker-compose.yml и .env для вложенного `docker compose run`
REPO_ROOT = os.environ.get("S2V_ROOT", "")


@dataclass
class ActionHandler:
    """Обработчик действия конвейера: надпись и построение команды.

    build_command(state) -> список аргументов команды или None,
    если prerequisites не выполнены / действие ещё не реализовано.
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


# Реестр действий: id кнопки -> обработчик. Сюда добавляются реакции
# на остальные кнопки (music, voice, prompts, render, assemble) по мере
# реализации; у реализованных — build_command, у остальных — отсутствует.
ACTION_HANDLERS: dict[str, ActionHandler] = {
    "segment": ActionHandler(label="Сегментация", build_command=build_segment_command),
}


@dataclass
class ProcessInfo:
    """Запись реестра запущенного docker compose процесса."""

    id: str
    project: str
    action: str
    label: str
    started: float = field(default_factory=time.monotonic)
    process: asyncio.subprocess.Process | None = None
    exit_code: int | None = None
    output: deque[str] = field(default_factory=lambda: deque(maxlen=200))

    @property
    def running(self) -> bool:
        return self.process is not None and self.exit_code is None

    def status_line(self) -> str:
        if self.exit_code is None:
            elapsed = int(time.monotonic() - self.started)
            return f"[yellow]▶[/yellow] выполняется {elapsed // 60:02d}:{elapsed % 60:02d}"
        mark = OK if self.exit_code == 0 else FAIL
        return f"{mark} завершён (код {self.exit_code})"


def is_action_running(processes: dict[str, ProcessInfo], project: str, action: str) -> bool:
    """Есть ли запущенный процесс этого действия для проекта (лок кнопки)."""
    return any(
        p.project == project and p.action == action and p.running
        for p in processes.values()
    )


def _http_reachable(url: str) -> bool:
    """Доступен ли сервис: любой HTTP-ответ (даже 4xx) означает доступность."""
    if not url:
        return False
    try:
        requests.get(url, timeout=SERVICE_TIMEOUT)
        return True
    except requests.RequestException:
        return False


def check_llm() -> bool:
    """Доступен ли LLM-эндпоинт (OPENAI_BASE_URL)."""
    return _http_reachable(f"{OPENAI_BASE_URL}/models")


def check_comfy() -> bool:
    """Доступен ли ComfyUI (COMFY_URL)."""
    return _http_reachable(f"{COMFY_URL}/system_stats")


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

    return {
        "name": name,
        "audio": has(f"{name}.mp3"),
        "struct": has(f"music/struct/{name}.json"),
        "vocals": has(f"music/demix/htdemucs/{name}/vocals.wav"),
        "voice": has(f"{name}-voice.md"),
        "prompt": has(f"{name}-prompt.md"),
        "overview": has(f"{name}-000-segment.md"),
        "seg_count": len(seg_nums),
        "missing_prompts": missing_prompts,
        "missing_render": missing_render,
        "draft": has(f"{name}-draft.mp4"),
        "fcpxml": has(f"{name}.fcpxml"),
    }


def build_rows(state: dict) -> list[tuple[str, str]]:
    """Строки таблицы состояния проекта: (раздел, статус)."""
    name = state["name"]
    base = PROJECTS_DIR / name

    def has(rel: str) -> bool:
        return (base / rel).exists()

    # 0 сегментов — всегда красный: проверять нечего
    if state["seg_count"] == 0:
        prompts_status = f"{FAIL} 0 сегмент(ов)"
        render_status = f"{FAIL} 0 сегмент(ов)"
    else:
        prompts_status = (
            f"{OK} {state['seg_count']} сегмент(ов)" if state["missing_prompts"] == 0
            else f"{FAIL} нет у {state['missing_prompts']} сегмент(ов)"
        )
        render_status = (
            f"{OK} {state['seg_count']} сегмент(ов)" if state["missing_render"] == 0
            else f"{FAIL} нет у {state['missing_render']} сегмент(ов)"
        )

    rows = [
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
        ("Промпты сцен", prompts_status),
        ("Рендер (png+mp4)", render_status),
        (
            "Черновик",
            f"{OK} {name}-draft.mp4" if state["draft"] else f"{FAIL} {name}-draft.mp4",
        ),
        (
            "FCPXML",
            f"{OK} {name}.fcpxml" if state["fcpxml"] else f"{FAIL} {name}.fcpxml",
        ),
    ]
    return rows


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


class StatusFooter(Footer):
    """Подвал с центральным статусом внешних сервисов (LLM / Comfy)."""

    def compose(self) -> ComposeResult:
        yield from super().compose()
        yield Label("LLM … Comfy …", id="services")


class TuiApp(App):
    """Список проектов story2video и состояние артефактов."""

    TITLE = "Story (or Music) to Video"

    # Защита от гонок при быстрой навигации: пока один show_project
    # не завершён, остальные ждут
    _project_lock = asyncio.Lock()

    # Реестр запущенных кнопками docker compose процессов: id -> ProcessInfo
    _processes: dict[str, ProcessInfo] = {}

    # Имя текущего проекта (для кнопок действий)
    _current_project: str = ""

    BINDINGS = [
        Binding("ctrl+q", "quit", "Выход", key_display="Ctrl+Q", show=True, priority=True),
    ]

    CSS = """
    #projects { width: 100%; height: 1fr; border: round $panel; }
    #info { width: 100%; height: 1fr; border: round $panel; }
    #sidebar { width: 30%; min-width: 20; height: 100%; }
    #refresh { width: 100%; margin: 1 0 0 0; }
    #right { width: 70%; height: 100%; }
    #actions { height: auto; margin: 1 0 0 0; }
    #actions Button { margin: 0 1 0 0; min-width: 14; }
    #processes-panel { width: 100%; height: auto; max-height: 12; border: round $panel; margin: 1 0 0 0; }
    #processes { width: 100%; height: auto; max-height: 10; }
    StatusFooter #services { width: 1fr; text-align: center; margin: 0; }
    """

    def compose(self) -> ComposeResult:
        yield Header()
        # Слева — список проектов и кнопка обновления под ним;
        # справа — таблица состояния, кнопки действий и панель процессов
        with Horizontal():
            with Vertical(id="sidebar"):
                yield ListView(id="projects")
                yield Button("⟳ Обновить", id="refresh")
            with Vertical(id="right"):
                yield DataTable(id="info")
                yield Horizontal(id="actions")
                with Vertical(id="processes-panel"):
                    yield ListView(id="processes")
        # Подвал: хоткеи по краям, статус внешних сервисов по центру
        yield StatusFooter()

    async def on_mount(self) -> None:
        # Заголовки панелей (после монтирования виджетов)
        self.query_one("#projects", ListView).border_title = "Проекты"
        self.query_one("#info", DataTable).border_title = "О проекте"
        self.query_one("#processes-panel", Vertical).border_title = "Процессы"
        self.query_one("#info", DataTable).add_columns("Раздел", "Статус")
        await self.reload_projects()
        self.check_services()
        self.set_interval(SERVICE_CHECK_INTERVAL, self.check_services)
        # Периодическое обновление панели процессов (таймеры, статусы)
        self.set_interval(1.0, self.refresh_processes)

    @work
    async def check_services(self) -> None:
        """Проверить доступность LLM и Comfy в фоне и обновить подвал.

        Сетевые запросы уходят в отдельный поток (asyncio.to_thread),
        чтобы не блокировать интерфейс. Label запрашивается в момент
        обновления: Footer пересобирает содержимое, когда биндинги
        готовы, и ранняя ссылка может устареть.
        """
        services: Label = self.query_one("#services", Label)
        services.update("LLM … Comfy …")
        llm_ok, comfy_ok = await asyncio.gather(
            asyncio.to_thread(check_llm),
            asyncio.to_thread(check_comfy),
        )
        # повторный запрос: за время ожидания дерево могло пересобраться
        self.query_one("#services", Label).update(
            f"LLM {OK if llm_ok else FAIL}  Comfy {OK if comfy_ok else FAIL}"
        )

    async def reload_projects(self) -> None:
        """Перечитать список проектов из /projects и показать первый."""
        projects: ListView = self.query_one("#projects", ListView)
        projects.clear()

        if not PROJECTS_DIR.is_dir():
            projects.append(ListItem(Label(f"Каталог {PROJECTS_DIR} не найден")))
            return

        for base in sorted(p for p in PROJECTS_DIR.iterdir() if p.is_dir()):
            projects.append(ListItem(Label(base.name), name=base.name))

        if len(projects.children) > 0:
            projects.index = 0
            await self.show_project(projects.children[0])

    async def show_project(self, item: ListItem) -> None:
        """Заполнить таблицу и кнопки действий для выбранного проекта."""
        async with self._project_lock:
            table: DataTable = self.query_one("#info", DataTable)
            table.clear()
            actions: Horizontal = self.query_one("#actions", Horizontal)
            # Дождаться фактического удаления старых кнопок: иначе mount
            # новых с теми же id упадёт с DuplicateIds
            await actions.remove_children()
            base = PROJECTS_DIR / str(item.name or "")
            if not base.is_dir():
                return
            state = analyze_project(base)
            self._current_project = state["name"]
            for section, status in build_rows(state):
                table.add_row(section, status)
            # Динамические кнопки доступных действий этапа конвейера;
            # если для проекта уже запущено это действие — кнопка disabled
            for action_id, label in pipeline_buttons(state):
                disabled = is_action_running(self._processes, state["name"], action_id)
                actions.mount(Button(label, id=f"action-{action_id}", disabled=disabled))

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "refresh":
            await self.reload_projects()
            self.check_services()
            return
        if event.button.id and event.button.id.startswith("action-"):
            action_id = event.button.id[len("action-"):]
            await self.start_action(action_id)

    async def start_action(self, action_id: str) -> None:
        """Запустить действие конвейера для текущего проекта.

        Универсальный механизм: обработчик берётся из ACTION_HANDLERS,
        команда строится его build_command по состоянию проекта.
        """
        handler = ACTION_HANDLERS.get(action_id)
        if handler is None:
            self.notify(f"Действие {action_id} пока не реализовано")
            return
        project_name = self._current_project
        if not project_name:
            self.notify("Проект не выбран")
            return
        if is_action_running(self._processes, project_name, action_id):
            self.notify(f"{project_name}: {handler.label} уже запущен")
            return
        if not REPO_ROOT or not (Path(REPO_ROOT) / "docker-compose.yml").exists():
            self.notify("S2V_ROOT не задан или не найден docker-compose.yml")
            return

        state = analyze_project(PROJECTS_DIR / project_name)
        command = handler.build_command(state)
        if command is None:
            self.notify(f"{project_name}: условия для «{handler.label}» не выполнены")
            return

        proc_info = ProcessInfo(
            id=uuid.uuid4().hex[:8],
            project=project_name,
            action=action_id,
            label=handler.label,
        )
        self._processes[proc_info.id] = proc_info
        self.refresh_processes()

        try:
            proc_info.process = await asyncio.create_subprocess_exec(
                *command,
                cwd=REPO_ROOT,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except OSError as exc:
            proc_info.exit_code = -1
            proc_info.output.append(f"ошибка запуска: {exc}")
            self.refresh_processes()
            return

        # Наблюдение за процессом: копим вывод, по завершении — статус
        # и обновление карточки проекта (могли появиться новые файлы)
        asyncio.create_task(self._watch_process(proc_info))

    async def _watch_process(self, proc_info: ProcessInfo) -> None:
        """Читать вывод процесса и обновить реестр/панель по завершении."""
        assert proc_info.process is not None
        if proc_info.process.stdout is not None:
            async for raw in proc_info.process.stdout:
                proc_info.output.append(raw.decode("utf-8", errors="replace").rstrip())
        proc_info.exit_code = await proc_info.process.wait()
        self.refresh_processes()
        # Если завершённый процесс относится к открытому проекту —
        # обновить таблицу и кнопки (могли появиться новые файлы)
        if self._current_project == proc_info.project:
            projects: ListView = self.query_one("#projects", ListView)
            for item in projects.children:
                if str(item.name) == proc_info.project:
                    await self.show_project(item)
                    break

    def refresh_processes(self) -> None:
        """Отрисовать панель запущенных docker compose процессов."""
        processes: ListView = self.query_one("#processes", ListView)
        processes.clear()
        if not self._processes:
            processes.append(ListItem(Label("[dim]Процессов нет[/dim]")))
            return
        # Свежие сверху
        for info in sorted(
            self._processes.values(), key=lambda p: p.started, reverse=True
        ):
            text = (
                f"{info.project} · {info.label.replace(chr(10), ' ')} · "
                f"{info.status_line()}"
            )
            processes.append(ListItem(Label(text), name=info.id))

    async def on_list_view_selected(self, event: ListView.Selected) -> None:
        await self.show_project(event.item)

    async def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        if event.item is not None:
            await self.show_project(event.item)


if __name__ == "__main__":
    TuiApp().run()