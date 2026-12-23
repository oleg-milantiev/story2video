"""Статус внешних сервисов story2video: LLM и ComfyUI.

Проверки доступности (чистые функции, requests) и виджет подвала
с центральным статусом.
"""

import asyncio
import os

import requests
from textual import work
from textual.app import ComposeResult
from textual.css.query import NoMatches
from textual.widgets import Footer, Label

from project import FAIL, OK

# Эндпоинты внешних сервисов (из .env): LLM — OpenAI-совместимый, Comfy — ComfyUI
COMFY_URL = os.environ.get("COMFY_URL", "").rstrip("/")
OPENAI_BASE_URL = os.environ.get("OPENAI_BASE_URL", "").rstrip("/")
# Интервал автообновления статуса сервисов, секунд
SERVICE_CHECK_INTERVAL = 30
SERVICE_TIMEOUT = 3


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


@work
async def check_services(app) -> None:
    """Проверить доступность LLM и Comfy в фоне и обновить подвал.

    Сетевые запросы уходят в отдельный поток (asyncio.to_thread),
    чтобы не блокировать интерфейс. Label запрашивается в момент
    обновления: Footer пересобирает содержимое, когда биндинги
    готовы, и ранняя ссылка может устареть.
    """
    try:
        services: Label = app.query_one("#services", Label)
    except NoMatches:
        # приложение уже закрывается — обновлять нечего
        return
    services.update("LLM … Comfy …")
    llm_ok, comfy_ok = await asyncio.gather(
        asyncio.to_thread(check_llm),
        asyncio.to_thread(check_comfy),
    )
    # повторный запрос: за время ожидания дерево могло пересобраться,
    # а при выходе приложения — быть уже уничтожено (NoMatches)
    try:
        app.query_one("#services", Label).update(
            f"LLM {OK if llm_ok else FAIL}  Comfy {OK if comfy_ok else FAIL}"
        )
    except NoMatches:
        pass


class StatusFooter(Footer):
    """Подвал с центральным статусом внешних сервисов (LLM / Comfy)."""

    def compose(self) -> ComposeResult:
        yield from super().compose()
        yield Label("LLM … Comfy …", id="services")