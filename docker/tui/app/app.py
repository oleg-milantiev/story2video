"""TUI story2video: список проектов и состояние их файлов.

Слева — список папок-проектов в /projects, справа — таблица
артефактов проекта (аудио, транскрипция, промпты, сегменты, рендер),
кнопки действий конвейера и панель запущенных процессов.
Выход — Ctrl+Q.

Логика разнесена по модулям:
- project.py  — анализ состояния проекта, строки таблицы, кнопки;
- services.py — статус внешних сервисов (LLM / Comfy);
- actions.py  — реестр обработчиков действий (команды запуска);
- processes.py— реестр запущенных docker compose процессов.
"""

import asyncio

from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Button, DataTable, Label, ListItem, ListView

from actions import ACTION_HANDLERS, COMFY_ACTIONS, LLM_ACTIONS, project_dir
from dialogs import StyleDialog
from processes import ProcessRegistry, REPO_ROOT
from project import PROJECTS_DIR, analyze_project, build_rows, pipeline_buttons
from services import SERVICE_CHECK_INTERVAL, StatusFooter, check_comfy, check_llm, check_services


class TuiApp(App):
    """Список проектов story2video и состояние артефактов."""

    TITLE = "Story (or Music) to Video"

    # Защита от гонок при быстрой навигации: пока один show_project
    # не завершён, остальные ждут
    _project_lock = asyncio.Lock()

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

    def __init__(self) -> None:
        super().__init__()
        # Реестр процессов: по завершении обновляем карточку проекта
        self._procs = ProcessRegistry(on_finished=self._on_process_finished)

    def compose(self) -> ComposeResult:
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
        check_services(self)
        self.set_interval(SERVICE_CHECK_INTERVAL, lambda: check_services(self))
        # Периодическое обновление панели процессов (таймеры, статусы)
        self.set_interval(1.0, self.refresh_processes)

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
                disabled = self._procs.is_action_running(state["name"], action_id)
                actions.mount(Button(label, id=f"action-{action_id}", disabled=disabled))

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "refresh":
            await self.reload_projects()
            check_services(self)
            return
        if event.button.id and event.button.id.startswith("action-"):
            action_id = event.button.id[len("action-"):]
            # Промпты: перед запуском спрашиваем стилизацию ролика
            # (модалка с TextArea); отмена — запуск не выполняется
            if action_id == "prompts":
                self.prompt_style()
                return
            await self.start_action(action_id)

    @work
    async def prompt_style(self) -> None:
        """Запросить стилизацию у пользователя и запустить промпты.

        Текст сохраняется в артефакт проекта {name}-style.md (его
        подхватывает build_prompts_command через --style); пустой текст
        удаляет файл. Отмена в диалоге — никакого запуска.

        Работает как worker: push_screen_wait с wait_for_dismiss
        требует worker-контекст (Textual 8.x).
        """
        name = self._current_project
        if not name:
            self.notify("Проект не выбран")
            return
        style_path = project_dir(name) / f"{name}-style.md"
        initial = ""
        if style_path.is_file():
            try:
                initial = style_path.read_text(encoding="utf-8")
            except OSError:
                initial = ""
        text = await self.push_screen_wait(StyleDialog(name, initial))
        if text is None:
            return  # Отмена — не запускаем
        if text.strip():
            style_path.write_text(text.strip() + "\n", encoding="utf-8")
        else:
            style_path.unlink(missing_ok=True)
        # Обновить карточку сразу: строка «Стилизация ролика» в таблице
        # должна показать новый артефакт не дожидаясь завершения процесса
        projects: ListView = self.query_one("#projects", ListView)
        for item in projects.children:
            if str(item.name) == name:
                await self.show_project(item)
                break
        await self.start_action("prompts")

    async def start_action(self, action_id: str) -> None:
        """Запустить действие конвейера для текущего проекта.

        Универсальный механизм: обработчик берётся из ACTION_HANDLERS,
        команда строится его build_command по состоянию проекта,
        запуск и наблюдение — через ProcessRegistry.
        """
        handler = ACTION_HANDLERS.get(action_id)
        if handler is None:
            self.notify(f"Действие {action_id} пока не реализовано")
            return
        project_name = self._current_project
        if not project_name:
            self.notify("Проект не выбран")
            return
        if self._procs.is_action_running(project_name, action_id):
            self.notify(f"{project_name}: {handler.label} уже запущен")
            return
        # Действия, зависящие от LLM: без доступного эндпоинта не запускаем
        # (кнопка активна, но при клике показываем уведомление)
        if action_id in LLM_ACTIONS and not await asyncio.to_thread(check_llm):
            self.notify("LLM недоступна", severity="error")
            return
        # Рендер генерирует png/mp4 через ComfyUI: без него запуск не выполняем
        if action_id in COMFY_ACTIONS and not await asyncio.to_thread(check_comfy):
            self.notify("Comfy недоступен", severity="error")
            return
        if not REPO_ROOT or not (REPO_ROOT / "docker-compose.yml").exists():
            self.notify("S2V_ROOT не задан или не найден docker-compose.yml")
            return

        state = analyze_project(project_dir(project_name))
        command = handler.build_command(state)
        if command is None:
            self.notify(f"{project_name}: условия для «{handler.label}» не выполнены")
            return

        self.refresh_processes()
        info = await self._procs.start(project_name, action_id, handler.label, command)
        self.refresh_processes()
        if info.exit_code == -1:
            self.notify(
                f"✘ {project_name}: {handler.label.replace(chr(10), ' ')} — "
                f"{info.output[-1] if info.output else 'ошибка запуска'}",
                severity="error",
            )
        else:
            self.notify(f"▶ Старт: {project_name} · {handler.label.replace(chr(10), ' ')}")

    async def _on_process_finished(self, info) -> None:
        """Процесс завершился: уведомление, панель, и если проект открыт — карточку."""
        label = info.label.replace(chr(10), " ")
        mark = "✔" if info.exit_code == 0 else "✘"
        self.notify(
            f"{mark} Завершено: {info.project} · {label} (код {info.exit_code})",
            severity="error" if info.exit_code != 0 else "information",
        )
        self.refresh_processes()
        if self._current_project != info.project:
            return
        projects: ListView = self.query_one("#projects", ListView)
        for item in projects.children:
            if str(item.name) == info.project:
                await self.show_project(item)
                break

    def refresh_processes(self) -> None:
        """Отрисовать панель запущенных docker compose процессов."""
        processes: ListView = self.query_one("#processes", ListView)
        processes.clear()
        infos = self._procs.sorted_newest_first()
        if not infos:
            processes.append(ListItem(Label("[dim]Процессов нет[/dim]")))
            return
        # Свежие сверху
        for info in infos:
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