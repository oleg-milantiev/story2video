"""Реестр запущенных кнопками TUI процессов.

ProcessRegistry хранит ProcessInfo по каждому запуску, умеет запускать
новые процессы, следить за их выводом и завершением, проверять,
не идёт ли уже такое действие для проекта (лок кнопки). Команды могут
быть локальными (python-скрипты из /app внутри контейнера app) и
docker-командами (docker compose run music/voice через docker.sock).
"""

import asyncio
import os
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable

from project import FAIL, OK

# Тип колбэка завершения: receives ProcessInfo
FinishedCallback = Callable[["ProcessInfo"], Awaitable[None]]

# Корень репозитория на хосте (выставляет run.sh через S2V_ROOT):
# он же смонтирован в контейнер по тому же пути — там лежит
# docker-compose.yml и .env для вложенного `docker compose run`
REPO_ROOT = Path(os.environ.get("S2V_ROOT", ""))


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


class ProcessRegistry:
    """Реестр процессов: запуск, наблюдение, лок действий, отрисовка.

    on_finished(info) вызывается после завершения любого процесса —
    приложение использует его, чтобы обновить карточку проекта.
    """

    def __init__(self, on_finished: FinishedCallback | None = None) -> None:
        self._processes: dict[str, ProcessInfo] = {}
        self._on_finished = on_finished

    @property
    def all(self) -> dict[str, ProcessInfo]:
        return self._processes

    def is_action_running(self, project: str, action: str) -> bool:
        """Есть ли запущенный процесс этого действия для проекта (лок кнопки)."""
        return any(
            p.project == project and p.action == action and p.running
            for p in self._processes.values()
        )

    def sorted_newest_first(self) -> list[ProcessInfo]:
        """Все процессы, свежие сверху (для панели «Процессы»)."""
        return sorted(self._processes.values(), key=lambda p: p.started, reverse=True)

    async def start(
        self, project: str, action: str, label: str, command: list[str] | str
    ) -> ProcessInfo:
        """Запустить команду (локальную или docker compose) и следить за ней.

        command — список аргументов или строка (обёрнута в sh -c,
        поддерживает && и пайпы). Возвращает ProcessInfo; при ошибке
        запуска exit_code = -1, подробности — в output.
        """
        argv = ["sh", "-c", command] if isinstance(command, str) else command
        info = ProcessInfo(
            id=uuid.uuid4().hex[:8],
            project=project,
            action=action,
            label=label,
        )
        self._processes[info.id] = info
        try:
            info.process = await asyncio.create_subprocess_exec(
                *argv,
                cwd=str(REPO_ROOT),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except OSError as exc:
            info.exit_code = -1
            info.output.append(f"ошибка запуска: {exc}")
            return info
        asyncio.create_task(self._watch(info))
        return info

    async def _watch(self, info: ProcessInfo) -> None:
        """Читать вывод процесса; по завершении — статус и on_finished."""
        assert info.process is not None
        if info.process.stdout is not None:
            async for raw in info.process.stdout:
                info.output.append(raw.decode("utf-8", errors="replace").rstrip())
        info.exit_code = await info.process.wait()
        if self._on_finished is not None:
            await self._on_finished(info)