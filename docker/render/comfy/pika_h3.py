"""Pika H3 Flex — Reference-to-Video/Audio адаптеры (MiniMax H3).

Workflow:
- REF2VA: ``video_pika_h3_flex_ref2va.json``

Особенность конвейера: это reference-to-video генератор, принимающий
на вход картинки и звук-референсы:

- от 0 до 9 картинок (``ref_images.ref_image_0..8``, узел autogrow);
- от 0 до 3 аудиофайлов (``ref_audios.ref_audio_0..2``);
- 0 картинок и 0 аудио — режим text-to-video;
- референсное видео (``ref_videos``) пока НЕ реализуем.

FPS в workflow зашит (25, узлы ``131``/``152``), поэтому наружу
выносится только длительность в секундах.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional, Sequence, Union

from comfy.client import ComfyClient
from comfy.exceptions import ComfyWorkflowError
from comfy.workflow import (
    WorkflowResult,
    load_workflow,
    set_node_input,
    resolve_seed,
    _upload_one,
)

# ------------------------------------------------------------------
# REF2VA — Pika H3 Flex reference-to-video/audio
# ------------------------------------------------------------------

_REF2VA_WF = "video_pika_h3_flex_ref2va.json"

# Узлы workflow (см. pipeline/video_pika_h3_flex_ref2va.json)
_REF2VA_PROMPT = "138"     # PrimitiveStringMultiline — value
_REF2VA_DURATION = "132"   # PrimitiveFloat — value (секунды)
_REF2VA_SEED = "129"       # RandomNoise — noise_seed
_REF2VA_ASPECT = "115"     # ResolutionSelector — aspect_ratio
_REF2VA_REFNODE = "136"    # MiniMaxH3ReferenceToVideo

# Demo-узлы из исходного JSON (LoadImage с тестовыми картинками) —
# при генерации удаляются и подключаются свои LoadImage/LoadAudio.
_REF2VA_DEMO_NODES = ("149", "150")


class PikaH3Ref2VAAdapter:
    """Reference-to-video/audio для Pika H3 Flex (MiniMax H3).

    Workflow: ``video_pika_h3_flex_ref2va.json``

    Adjustable inputs:
    - Node ``138`` (PrimitiveStringMultiline) ``value`` — промпт.
    - Node ``132`` (PrimitiveFloat) ``value`` — длительность в секундах.
    - Node ``115`` (ResolutionSelector) ``aspect_ratio``.
    - Node ``129`` (RandomNoise) ``noise_seed``.
    - Node ``115`` (ResolutionSelector) ``megapixels`` — необязательный
      переопределение (по умолчанию из workflow).

    Референсы:
    - Картинки (0–9): каждая загружается в отдельный ``LoadImage`` и
      подключается к ``136`` как ``ref_images.ref_image_{i}``.
    - Аудио (0–3): каждое загружается в отдельный ``LoadAudio`` и
      подключается к ``136`` как ``ref_audios.ref_audio_{j}``.

    TODO: суммарная длительность аудио-референсов не должна превышать
    15 секунд — пока не проверяется.

    Usage::

        adapter = PikaH3Ref2VAAdapter()
        result = adapter.generate(
            prompt="...",
            client=client,
            images=["face.png", "station.png"],   # 0..9
            audios=["theme.wav"],                 # 0..3
            duration=5.0,
        )
    """

    WORKFLOW = _REF2VA_WF
    MAX_IMAGES = 9
    MAX_AUDIOS = 3

    ASPECT_H = "16:9 (Widescreen)"
    ASPECT_V = "9:16 (Portrait Widescreen)"

    def generate(
        self,
        prompt: str,
        client: ComfyClient,
        images: Optional[Sequence[Union[str, Path]]] = None,
        audios: Optional[Sequence[Union[str, Path]]] = None,
        duration: float = 5.0,
        portrait: bool = False,
        megapixels: Optional[float] = None,
        seed: Optional[int] = None,
        output_path: Optional[str] = None,
        max_wait: float = 1800.0,
    ) -> WorkflowResult:
        images = list(images or [])
        audios = list(audios or [])

        if len(images) > self.MAX_IMAGES:
            raise ComfyWorkflowError(
                f"Pika H3 REF2VA поддерживает не более {self.MAX_IMAGES} "
                f"картинок-референсов (получено {len(images)})."
            )
        if len(audios) > self.MAX_AUDIOS:
            raise ComfyWorkflowError(
                f"Pika H3 REF2VA поддерживает не более {self.MAX_AUDIOS} "
                f"аудио-референсов (получено {len(audios)})."
            )
        # TODO: проверить суммарную длительность аудио (лимит 15 секунд).

        workflow = load_workflow(self.WORKFLOW)

        # --- Базовые параметры ---
        set_node_input(workflow, _REF2VA_PROMPT, "value", prompt,
                       workflow_name=self.WORKFLOW)
        set_node_input(workflow, _REF2VA_DURATION, "value", duration,
                       workflow_name=self.WORKFLOW)
        set_node_input(workflow, _REF2VA_SEED, "noise_seed", resolve_seed(seed),
                       workflow_name=self.WORKFLOW)
        set_node_input(workflow, _REF2VA_ASPECT, "aspect_ratio",
                       self.ASPECT_V if portrait else self.ASPECT_H,
                       workflow_name=self.WORKFLOW)
        if megapixels is not None:
            set_node_input(workflow, _REF2VA_ASPECT, "megapixels", megapixels,
                           workflow_name=self.WORKFLOW)

        # --- Зачистка demo-содержимого исходного workflow ---
        self._strip_demo_refs(workflow)

        # --- Картинки-референсы (0..9) ---
        next_id = _next_free_id(workflow)
        for idx, filepath in enumerate(images):
            filename = _upload_one(filepath, client)
            load_node = str(next_id)
            next_id += 1
            workflow[load_node] = {
                "inputs": {"image": filename},
                "class_type": "LoadImage",
                "_meta": {"title": f"LoadImage (Picture {idx + 1})"},
            }
            set_node_input(workflow, _REF2VA_REFNODE,
                           f"ref_images.ref_image_{idx}", [load_node, 0],
                           workflow_name=self.WORKFLOW)

        # --- Аудио-референсы (0..3) ---
        # TODO: суммарная длительность аудио должна быть <= 15 секунд —
        #       проверка не реализована.
        for jdx, filepath in enumerate(audios):
            filename = self._upload_audio(filepath, client)
            load_node = str(next_id)
            next_id += 1
            workflow[load_node] = {
                "inputs": {"audio": filename},
                "class_type": "LoadAudio",
                "_meta": {"title": f"LoadAudio (Audio {jdx + 1})"},
            }
            set_node_input(workflow, _REF2VA_REFNODE,
                           f"ref_audios.ref_audio_{jdx}", [load_node, 0],
                           workflow_name=self.WORKFLOW)

        gen_result = client.generate(workflow, max_wait=max_wait)
        if not gen_result.video_refs:
            raise ComfyWorkflowError(
                f"Expected video output but got none (prompt_id={gen_result.prompt_id}; "
                             f"{gen_result.outputs_summary()})"
            )

        vid_ref = gen_result.video_refs[0]
        dest = client.download_video(vid_ref, output_path or vid_ref.filename)
        size = dest.stat().st_size

        return WorkflowResult(
            prompt_id=gen_result.prompt_id,
            workflow_filename=self.WORKFLOW,
            local_output_path=str(dest),
            size_bytes=size,
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _strip_demo_refs(workflow: Dict[str, Any]) -> None:
        """Убрать demo-референсы исходного JSON.

        В workflow зашиты две тестовые картинки (узлы ``149``/``150``)
        и ссылка ``ref_images.ref_image_0``. При любой конфигурации
        референсов задаёт их адаптер, поэтому demo-содержимое удаляется;
        при 0 картинок нода остаётся без ``ref_image_*`` — это режим
        text-to-video (у autogrow-входа min=0).
        """
        for node_id in _REF2VA_DEMO_NODES:
            workflow.pop(node_id, None)

        ref_inputs = workflow.get(_REF2VA_REFNODE, {}).get("inputs", {})
        for key in [k for k in ref_inputs if k.startswith("ref_images.ref_image_")]:
            del ref_inputs[key]
        for key in [k for k in ref_inputs if k.startswith("ref_audios.ref_audio_")]:
            del ref_inputs[key]

    @staticmethod
    def _upload_audio(filepath: Union[str, Path], client: ComfyClient) -> str:
        """Загрузить аудиофайл и вернуть имя на сервере.

        ComfyUI принимает аудио тем же эндпоинтом ``/upload/image``
        (используется нодами ``LoadAudio`` с ``audio_upload``).
        """
        result = client.upload_image(filepath)
        return result.filename


def _next_free_id(workflow: Dict[str, Any]) -> int:
    """Найти следующий свободный числовой ID узла (как в QwenEditAdapter)."""
    max_id = 0
    for nid in workflow.keys():
        parts = str(nid).split(":")
        try:
            max_id = max(max_id, int(parts[0]))
        except (ValueError, IndexError):
            pass
    return max_id + 1000