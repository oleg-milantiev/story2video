"""Кооперативная остановка рендера по клавише ``q`` (выход после сегмента).

Поток-читалка (daemon) слушает stdin: при строке ``q`` (или ``й``/``Й`` —
та же клавиша в русской раскладке) поднимается флаг. Циклы рендера
(image/video) проверяют флаг между сегментами и корректно завершаются,
не прерывая генерацию на середине. Если stdin недоступен (нет TTY /
процесс запущен без ввода), поток просто завершается — кнопка
отключается, поведение не меняется.
"""

from __future__ import annotations

import sys
import threading


class StopController:
    """Флаг «выйти после текущего сегмента», устанавливаемый по ``q``/``й``."""

    # Клавиши остановки: латинская q и та же клавиша в русской раскладке.
    _KEYS = frozenset({"q", "й"})

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """Запустить поток-читалку stdin (daemon, только один раз)."""
        if self._thread is not None:
            return
        self._thread = threading.Thread(
            target=self._read_loop, name="stop-watch", daemon=True
        )
        self._thread.start()

    def _read_loop(self) -> None:
        try:
            for line in sys.stdin:
                if line.strip().lower() in self._KEYS:
                    self._stop.set()
                    print(
                        "\n[q/й] Остановлено по запросу: выход после "
                        "завершения текущего сегмента",
                        flush=True,
                    )
                    return
        except (OSError, ValueError):
            # stdin недоступен (нет TTY / закрыт) — кнопка q отключена
            pass

    @property
    def stop_requested(self) -> bool:
        """Флаг установлен: заверши текущий сегмент и выходи."""
        return self._stop.is_set()


_controller: StopController | None = None


def get_controller() -> StopController:
    """Синглтон-контроллер остановки (общий для всех режимов рендера)."""
    global _controller
    if _controller is None:
        _controller = StopController()
    return _controller