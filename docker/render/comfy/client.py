"""Low-level ComfyUI HTTP client.

Handles connection, prompt submission, history polling,
and file upload/download via the ComfyUI REST API.
"""

from __future__ import annotations

import os
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

import requests

from comfy.exceptions import (
    ComfyConfigError,
    ComfyFileError,
    ComfyServerError,
    ComfyTimeoutError,
)


@dataclass
class OutputImageRef:
    """Reference to an image output produced by a workflow."""

    filename: str
    subfolder: str
    output_type: str  # "output", "input", etc.


@dataclass
class OutputVideoRef:
    """Reference to a video output produced by a workflow."""

    filename: str
    subfolder: str
    output_type: str


@dataclass
class GenerationResult:
    """Result of a workflow execution."""

    prompt_id: str
    status: str  # "completed", "error", etc.
    outputs: Dict[str, Any] = field(default_factory=dict)
    image_refs: list[OutputImageRef] = field(default_factory=list)
    video_refs: list[OutputVideoRef] = field(default_factory=list)

    def outputs_summary(self) -> str:
        """Краткое описание outputs для сообщений об ошибках.

        Показывает ключи каждого узла вывода (images/videos/gifs/...),
        чтобы было видно, куда ComfyUI положил результат — иначе
        «Expected video output but got none» невозможно диагностировать.
        """
        if not self.outputs:
            return "outputs: пусто"
        parts = []
        for node_id, node_out in self.outputs.items():
            keys = ", ".join(
                f"{k}({len(v)})" for k, v in node_out.items()
                if isinstance(v, list)
            ) or "—"
            parts.append(f"node {node_id}: {keys}")
        return "; ".join(parts)


@dataclass
class UploadResult:
    """Result of an upload operation."""

    filename: str
    subfolder: str = ""
    type_: str = "input"


class ComfyClient:
    """Low-level client for the ComfyUI REST API.

    Parameters
    ----------
    url : str, optional
        ComfyUI base URL.  Falls back to the ``COMFY_URL``
        environment variable.  If neither is set a
        :class:`ComfyConfigError` is raised.
    timeout : float, default 60
        Default timeout (seconds) for a single HTTP request.
    poll_interval : float, default 2.0
        Seconds between history polls.
    """

    def __init__(
        self,
        url: Optional[str] = None,
        timeout: float = 60.0,
        poll_interval: float = 2.0,
        max_retries: int = 3,
        submit_timeout: float = 300.0,
    ) -> None:
        self.url = self._resolve_url(url)
        self.timeout = timeout
        self.poll_interval = poll_interval
        self.max_retries = max_retries
        # Отдельный (увеличенный) таймаут для отправки промпта и загрузки
        # файлов: когда сервер занят длинной генерацией, он может не
        # читать тело запроса минуты — дефолтных 60 с не хватает, и
        # сервер логирует ConnectionResetError с our стороны обрыва.
        self.submit_timeout = submit_timeout
        self._session = requests.Session()

    # ------------------------------------------------------------------
    # HTTP с повторами
    # ------------------------------------------------------------------

    def _request_with_retry(
        self,
        method: str,
        url: str,
        *,
        timeout: Optional[float] = None,
        **kwargs,
    ) -> requests.Response:
        """HTTP-запрос с повторами при сетевых сбоях.

        ComfyUI может быть временно неотзывчив, пока занят генерацией
        (иначе один read timeout роняет весь пайплайн). Повторяем
        только идемпотентные операции: GET (история, /view) и загрузку
        файла. POST /prompt не повторяем — риска дубля генерации.
        """
        last_exc: Optional[Exception] = None
        for attempt in range(1, self.max_retries + 1):
            try:
                return self._session.request(
                    method, url, timeout=timeout or self.timeout, **kwargs
                )
            except (requests.Timeout, requests.ConnectionError) as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    time.sleep(self.poll_interval * attempt)
        raise ComfyServerError(
            f"ComfyUI не отвечает после {self.max_retries} попыток "
            f"({method} {url}): {last_exc}"
        ) from last_exc

    # ------------------------------------------------------------------
    # Public helpers
    # ------------------------------------------------------------------

    def ensure_url(self, url: Optional[str] = None) -> str:
        """Return *url* or fall back to ``COMFY_URL`` env var.

        Raises :class:`ComfyConfigError` if neither is available.
        """
        resolved = url or os.environ.get("COMFY_URL")
        if not resolved:
            raise ComfyConfigError(
                "ComfyUI URL is not set. "
                "Set COMFY_URL environment variable or pass --comfy-url."
            )
        # strip trailing slash for consistency
        return resolved.rstrip("/")

    def upload_image(
        self,
        filepath: str | Path,
        overwrite: bool = False,
    ) -> UploadResult:
        """Upload a local image file to the ComfyUI ``/upload/image`` endpoint.

        Returns the filename and subfolder reported by the server.
        """
        p = Path(filepath).resolve()
        if not p.is_file():
            raise ComfyFileError(f"File not found: {p}")

        filename = p.name
        with p.open("rb") as f:
            files = {"image": (filename, f, "application/octet-stream")}
            resp = self._request_with_retry(
                "POST",
                f"{self.url}/upload/image",
                files=files,
                timeout=self.submit_timeout,
                params={"overwrite": str(overwrite).lower()},
            )
        resp.raise_for_status()
        data = resp.json()

        stored_name = data.get("name", filename)
        subfolder = data.get("subfolder", "")
        return UploadResult(filename=stored_name, subfolder=subfolder)

    def download_output(
        self,
        ref: OutputImageRef | OutputVideoRef,
        destination: str | Path,
    ) -> Path:
        """Download an output file (image or video) via ``/view`` and save it locally.

        Returns the resolved destination path.
        """
        dest = Path(destination).resolve()
        view_url = (
            f"{self.url}/view"
            f"?filename={ref.filename}"
            f"&subfolder={ref.subfolder}"
            f"&type={ref.output_type}"
        )
        resp = self._request_with_retry(
            "GET", view_url, timeout=self.timeout * 3
        )
        resp.raise_for_status()
        dest.write_bytes(resp.content)
        if dest.stat().st_size == 0:
            raise ComfyFileError(
                f"Downloaded file is empty: {dest} "
                f"(prompt_id={getattr(self, '_last_prompt_id', '?')})"
            )
        return dest

    def download_video(
        self,
        ref: OutputVideoRef,
        destination: str | Path,
    ) -> Path:
        """Alias for ``download_output`` targeting a video reference."""
        return self.download_output(ref, destination)

    def generate(
        self,
        workflow: Dict[str, Any],
        prompt_id: Optional[str] = None,
        max_wait: float = 600.0,
    ) -> GenerationResult:
        """Submit a workflow and wait for it to finish.

        Parameters
        ----------
        workflow : dict
            Deep-copied workflow JSON with parameters already substituted.
        prompt_id : str, optional
            Optional client_id to associate with this prompt.
        max_wait : float
            Maximum seconds to wait before raising
            :class:`ComfyTimeoutError`.

        Returns
        -------
        GenerationResult
        """
        client_id = prompt_id or str(uuid.uuid4())
        self._last_prompt_id = client_id

        resp = self._session.post(
            f"{self.url}/prompt",
            json={"prompt": workflow, "client_id": client_id},
            timeout=self.submit_timeout,
        )
        resp.raise_for_status()
        body = resp.json()

        prompt_id_val = body.get("prompt_id", client_id)

        start = time.monotonic()
        while True:
            if time.monotonic() - start > max_wait:
                raise ComfyTimeoutError(
                    f"Generation did not finish within {max_wait}s "
                    f"(prompt_id={prompt_id_val})"
                )

            try:
                resp = self._request_with_retry(
                    "GET",
                    f"{self.url}/history/{prompt_id_val}",
                )
                resp.raise_for_status()
                history = resp.json()
            except (ComfyServerError, requests.RequestException) as exc:
                # Temporарная неотзывчивость сервера (занят генерацией)
                # не должна ронять прогон — продолжаем опрашивать
                # до исчерпания max_wait.
                print(
                    f"[comfy] опрос истории не удался, продолжаем ждать: {exc}",
                    file=sys.stderr,
                )
                time.sleep(self.poll_interval)
                continue

            if prompt_id_val not in history:
                time.sleep(self.poll_interval)
                continue

            entry = history[prompt_id_val]
            status_info = entry.get("status", {})
            messages = status_info.get("messages", [])
            for msg in messages:
                if msg[0] == "execution_error":
                    raise ComfyServerError(
                        f"Execution error on prompt {prompt_id_val}: "
                        f"{msg}"
                    )

            if status_info.get("completed"):
                return self._parse_result(entry, prompt_id_val)

            time.sleep(self.poll_interval)

    def get_history(self, prompt_id: str) -> Dict[str, Any]:
        """Return the raw history entry for a single prompt_id."""
        resp = self._request_with_retry(
            "GET", f"{self.url}/history/{prompt_id}"
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get(prompt_id, {})

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    @staticmethod
    def _resolve_url(url: Optional[str]) -> str:
        resolved = url or os.environ.get("COMFY_URL")
        if not resolved:
            raise ComfyConfigError(
                "ComfyUI URL is not set. "
                "Set COMFY_URL environment variable or pass --comfy-url."
            )
        return resolved.rstrip("/")

    # Расширения видеофайлов в выводе ComfyUI. GIF сюда не входит —
    # анимированные GIF/WEBP считаются картинками.
    _VIDEO_EXTS = (".mp4", ".webm", ".mov", ".mkv", ".avi", ".m4v")

    @classmethod
    def _parse_result(
        cls,
        entry: Dict[str, Any],
        prompt_id: str,
    ) -> GenerationResult:
        """Parse a history entry and extract image/video refs.

        Разные версии ComfyUI кладут результат SaveVideo под разными
        ключами: ``images`` (с ``metadata.kind == "video"``), ``videos``
        или ``gifs``. Поэтому перебираем все списки в outputs узла и
        классифицируем запись как видео по ``metadata.kind == "video"``
        либо по расширению файла — иначе на части версий видео теряется.
        """
        result = GenerationResult(
            prompt_id=prompt_id,
            status="completed",
            outputs=entry.get("outputs", {}),
        )

        for _node_id, node_out in result.outputs.items():
            for key, items in node_out.items():
                if not isinstance(items, list):
                    continue
                for item in items:
                    if not isinstance(item, dict) or "filename" not in item:
                        continue
                    meta = item.get("metadata", {})
                    is_video = (
                        meta.get("kind") == "video"
                        or str(item.get("filename", "")).lower()
                        .endswith(cls._VIDEO_EXTS)
                    )
                    ref_cls = OutputVideoRef if is_video else OutputImageRef
                    ref = ref_cls(
                        filename=item["filename"],
                        subfolder=item.get("subfolder", ""),
                        output_type=item.get("type", "output"),
                    )
                    (result.video_refs if is_video
                     else result.image_refs).append(ref)

        return result

    def close(self) -> None:
        """Close the underlying HTTP session."""
        self._session.close()

    def __enter__(self) -> "ComfyClient":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()
