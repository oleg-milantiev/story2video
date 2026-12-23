"""Модальные диалоги TUI story2video.

StyleDialog — запрос текста стилизации ролика перед запуском
визуализации: TextArea предзаполнена содержимым {name}-style.md
(если файл есть), кнопки «Отправить» / «Отмена».
Результат через dismiss: текст (возможно пустой) или None при отмене.
"""

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Label, TextArea


class StyleDialog(ModalScreen[str | None]):
    """Диалог стилизации ролика: текст или None (отмена)."""

    BINDINGS = [
        Binding("escape", "cancel", "Отмена", show=False),
    ]

    CSS = """
    StyleDialog {
        align: center middle;
    }
    #style-dialog {
        width: 90%;
        max-width: 100;
        height: 90%;
        border: round $panel;
        padding: 1 2;
        background: $surface;
    }
    #style-label {
        height: auto;
        margin: 0 0 1 0;
    }
    #style-text {
        height: 1fr;
        border: round $panel;
    }
    #style-buttons {
        height: auto;
        margin: 1 0 0 0;
        align: right middle;
    }
    #style-buttons Button {
        margin: 0 0 0 1;
        min-width: 12;
    }
    """

    def __init__(self, project: str, initial: str = "") -> None:
        super().__init__()
        self._project = project
        self._initial = initial

    def compose(self) -> ComposeResult:
        with Vertical(id="style-dialog"):
            yield Label(
                f"Стилизация ролика для проекта {self._project}\n"
                f"[dim]будет сохранена в {self._project}-style.md; "
                f"пустой текст — стилизация не используется[/dim]",
                id="style-label",
            )
            yield TextArea(self._initial, id="style-text")
            with Horizontal(id="style-buttons"):
                yield Button("Отправить", id="style-send", variant="primary")
                yield Button("Отмена", id="style-cancel", variant="error")

    @on(Button.Pressed, "#style-send")
    def send(self) -> None:
        self.dismiss(self.query_one("#style-text", TextArea).text)

    @on(Button.Pressed, "#style-cancel")
    def cancel(self) -> None:
        self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)