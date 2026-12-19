"""Workflow loader and per-mode adapters.

Each adapter is responsible for:
1. Loading the deep-copied workflow JSON from ``comfy/pipeline/``.
2. Substituting user parameters into the correct node inputs.
3. Calling the client to upload images, run the workflow and download outputs.

All workflows are stored relative to this package's directory,
not the caller's cwd.
"""

from __future__ import annotations

import copy
import json
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Union

from comfy.exceptions import ComfyWorkflowError

try:
    from comfy.client import ComfyClient
except ImportError:
    ComfyClient = Any  # type: ignore


# ------------------------------------------------------------------
# Package-level path to the pipeline directory
# ------------------------------------------------------------------

_PACKAGE_DIR = Path(__file__).resolve().parent
_PIPELINE_DIR = _PACKAGE_DIR / "pipeline"


# ------------------------------------------------------------------
# Workflow loader
# ------------------------------------------------------------------


def _resolve_workflow_path(filename: str) -> Path:
    """Return the absolute path to a workflow JSON inside the package."""
    p = _PIPELINE_DIR / filename
    if not p.is_file():
        raise ComfyWorkflowError(f"Workflow file not found: {p}")
    return p


def load_workflow(filename: str) -> Dict[str, Any]:
    """Load and return a deep copy of a workflow JSON."""
    path = _resolve_workflow_path(filename)
    with path.open("r", encoding="utf-8") as f:
        workflow = json.load(f)
    return copy.deepcopy(workflow)


def set_node_input(
    workflow: Dict[str, Any],
    node_id: str,
    field_name: str,
    value: Any,
    *,
    workflow_name: str = "",
) -> None:
    """Set a node input field.

    Raises :class:`ComfyWorkflowError` if the node does not exist.
    """
    if workflow_name:
        ctx = f" in {workflow_name}"
    else:
        ctx = ""

    if node_id not in workflow:
        raise ComfyWorkflowError(
            f"Cannot set {field_name}: node {node_id!r} not found{ctx}"
        )
    if "inputs" not in workflow[node_id]:
        workflow[node_id]["inputs"] = {}
    workflow[node_id]["inputs"][field_name] = value


# ------------------------------------------------------------------
# Result type
# ------------------------------------------------------------------


@dataclass
class WorkflowResult:
    """Result returned by an adapter's generate method."""

    prompt_id: str
    workflow_filename: str
    local_output_path: Optional[str] = None
    size_bytes: Optional[int] = None


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------


def resolve_seed(seed: Optional[int]) -> int:
    """Если seed не задан — возвращает случайный int.

    Иначе в ноде RandomNoise остаётся зашитый в JSON workflow seed,
    поэтому всегда выставляем результат этой функции.
    """
    if seed is None:
        return random.randint(0, 2**32 - 1)
    return seed


def _upload_one(
    filepath: Union[str, Path],
    client: "ComfyClient",
) -> str:
    """Upload a single image file and return its filename."""
    result = client.upload_image(filepath)
    return result.filename


def _download_first_image(
    client: "ComfyClient",
    result: Any,
    output_path: Optional[str] = None,
) -> tuple[str, int]:
    """Download the first image ref and return (path, size)."""
    if not result.image_refs:
        raise ComfyWorkflowError(
            f"Expected image output but got none "
            f"(prompt_id={result.prompt_id})"
        )
    img_ref = result.image_refs[0]
    if output_path:
        dest = client.download_output(img_ref, output_path)
    else:
        dest = client.download_output(img_ref, img_ref.filename)
    size = dest.stat().st_size
    return str(dest), size


# ------------------------------------------------------------------
# Qwen Image 2.1 Turbo — shared constants
# ------------------------------------------------------------------

_QWEN_T2I = "image_qwen_image_2_1_turbo_t2i.json"
_QWEN_T2I_NO_THINK = "image_qwen_image_2_1_turbo_t2i-no-think.json"
_QWEN_EDIT = "image_qwen_image_2_1_turbo_image_edit.json"

# ComfySwitchNode that routes prompt:
#   switch=true  → TextGenerate (thinking) — режим по умолчанию
#   switch=false → on_false = direct prompt
_QWEN_PROMPT_SWITCH = "459:474"
_QWEN_PROMPT_SWITCH_FIELD = "switch"

# TextGenerate — узел улучшения промпта (thinking-режим)
_QWEN_TEXTGEN = "459:471"
_QWEN_TEXTGEN_PROMPT_FIELD = "prompt"

# ResolutionSelector
_QWEN_RESOLUTION = "13"

# RandomNoise seed
_QWEN_SEED = "459:488"


# ------------------------------------------------------------------
# T2I adapters
# ------------------------------------------------------------------


class QwenT2IAdapter:
    """Text-to-image adapter for Qwen Image 2.1 Turbo.

    Workflow: ``image_qwen_image_2_1_turbo_t2i.json``

    Uses the thinking mode: the prompt is fed into TextGenerate (node
    ``459:471``), which improves it before image generation. For an
    unimproved prompt use :class:`QwenT2INoThinkAdapter`.

    Adjustable inputs:
    - Node ``459:471`` (TextGenerate) ``prompt`` — исходный промпт,
      switch ``459:474`` остаётся включённым (thinking).
    - Node ``13`` (ResolutionSelector) ``aspect_ratio``.
    - Node ``459:488`` (RandomNoise) ``noise_seed``.
    """

    WORKFLOW = _QWEN_T2I
    ASPECT_H = "16:9 (Widescreen)"
    ASPECT_V = "9:16 (Portrait Widescreen)"

    def generate(
        self,
        prompt: str,
        client: "ComfyClient",
        portrait: bool = False,
        seed: Optional[int] = None,
        output_path: Optional[str] = None,
        max_wait: float = 600.0,
    ) -> WorkflowResult:
        workflow = load_workflow(self.WORKFLOW)

        # Thinking-режим: switch=true → TextGenerate улучшает промпт.
        # Промпт без улучшения — это QwenT2INoThinkAdapter (switch=false).
        set_node_input(workflow, _QWEN_PROMPT_SWITCH, _QWEN_PROMPT_SWITCH_FIELD, True)
        set_node_input(workflow, _QWEN_TEXTGEN, _QWEN_TEXTGEN_PROMPT_FIELD, prompt,
                       workflow_name=self.WORKFLOW)

        set_node_input(workflow, _QWEN_RESOLUTION, "aspect_ratio",
                       self.ASPECT_V if portrait else self.ASPECT_H)

        set_node_input(workflow, _QWEN_SEED, "noise_seed", resolve_seed(seed))

        gen_result = client.generate(workflow, max_wait=max_wait)
        out_path, size = _download_first_image(client, gen_result, output_path)

        return WorkflowResult(
            prompt_id=gen_result.prompt_id,
            workflow_filename=self.WORKFLOW,
            local_output_path=out_path,
            size_bytes=size,
        )


class QwenT2INoThinkAdapter(QwenT2IAdapter):
    """Text-to-image (no-think) for Qwen Image 2.1 Turbo.

    Workflow: ``image_qwen_image_2_1_turbo_t2i-no-think.json``

    Same node layout as the thinking variant, но switch выключен:
    промпт идёт напрямую, без улучшения через TextGenerate.
    """

    WORKFLOW = _QWEN_T2I_NO_THINK
    ASPECT_H = QwenT2IAdapter.ASPECT_H
    ASPECT_V = QwenT2IAdapter.ASPECT_V

    def generate(
        self,
        prompt: str,
        client: "ComfyClient",
        portrait: bool = False,
        seed: Optional[int] = None,
        output_path: Optional[str] = None,
        max_wait: float = 600.0,
    ) -> WorkflowResult:
        workflow = load_workflow(self.WORKFLOW)

        # No-think: switch=false → промпт напрямую, без TextGenerate
        set_node_input(workflow, _QWEN_PROMPT_SWITCH, _QWEN_PROMPT_SWITCH_FIELD, False)
        set_node_input(workflow, _QWEN_PROMPT_SWITCH, "on_false", prompt)
        set_node_input(workflow, _QWEN_RESOLUTION, "aspect_ratio",
                       self.ASPECT_V if portrait else self.ASPECT_H)

        set_node_input(workflow, _QWEN_SEED, "noise_seed", resolve_seed(seed))

        gen_result = client.generate(workflow, max_wait=max_wait)
        out_path, size = _download_first_image(client, gen_result, output_path)

        return WorkflowResult(
            prompt_id=gen_result.prompt_id,
            workflow_filename=self.WORKFLOW,
            local_output_path=out_path,
            size_bytes=size,
        )


# ------------------------------------------------------------------
# Image Edit — 1..9 images with <image_N> references
# ------------------------------------------------------------------


class QwenEditAdapter:
    """Image-edit adapter for Qwen Image 2.1 Turbo.

    Workflow: ``image_qwen_image_2_1_turbo_image_edit.json``

    Multi-image mechanism:
    - Each image gets its own ``LoadImage`` node.
    - ``TextEncodeQwenImage21`` (459:474): ``images.image_1``, ``images.image_2``, ...
    - ``BatchImagesNode`` (459:485): ``images.image0``, ``images.image1``, ...

    The prompt should use ``<image_1>``, ``<image_2>``, … to reference each image.

    Supports **1–9 images**.
    """

    WORKFLOW = _QWEN_EDIT
    PROMPT_SWITCH = "459:484"       # ComfySwitchNode
    PROMPT_SWITCH_FIELD = "switch"
    # TextGenerate — узел улучшения промпта (prompt refine, thinking-режим)
    PROMPT_ENHANCER = "459:500"
    PROMPT_ENHANCER_PROMPT_FIELD = "prompt"
    IMG1_LOAD = "470"               # LoadImage — first
    IMG2_LOAD = "508"               # LoadImage — second
    MAX_IMAGES = 9

    def generate(
        self,
        prompt: str,
        images: Sequence[Union[str, Path]],
        client: "ComfyClient",
        seed: Optional[int] = None,
        output_path: Optional[str] = None,
        max_wait: float = 600.0,
        refine: bool = False,
    ) -> WorkflowResult:
        images = list(images)
        if len(images) < 1:
            raise ComfyWorkflowError("Image edit requires at least 1 image.")
        if len(images) > self.MAX_IMAGES:
            raise ComfyWorkflowError(
                f"Image edit supports up to {self.MAX_IMAGES} images "
                f"(got {len(images)})."
            )

        workflow = load_workflow(self.WORKFLOW)

        # Зачистка demo-подключений исходного workflow: узлы 470/508
        # предкачивлены в TextEncodeQwenImage21 и BatchImagesNode.
        # Адаптер создаёт свои LoadImage, поэтому лишние слоты удаляются
        # (иначе при 1 картинке в генерацию попадала бы demo-картинка).
        for nid in ("470", "508"):
            workflow.pop(nid, None)
        te_inputs = workflow["459:474"]["inputs"]
        for key in [k for k in te_inputs if k.startswith("images.image_")]:
            del te_inputs[key]
        batch_inputs = workflow["459:485"]["inputs"]
        for key in [k for k in batch_inputs if k.startswith("images.image")]:
            del batch_inputs[key]

        # Prompt: refine=False — промпт напрямую в TextEncodeQwenImage21;
        # refine=True — switch=true, промпт уходит в TextGenerate (459:500),
        # который улучшает его перед генерацией.
        if refine:
            set_node_input(workflow, self.PROMPT_SWITCH, self.PROMPT_SWITCH_FIELD, True)
            set_node_input(workflow, self.PROMPT_ENHANCER,
                           self.PROMPT_ENHANCER_PROMPT_FIELD, prompt,
                           workflow_name=self.WORKFLOW)
        else:
            set_node_input(workflow, self.PROMPT_SWITCH, "on_false", prompt)

        # Seed (случайный, если не задан)
        set_node_input(workflow, "459:504", "noise_seed", resolve_seed(seed))

        # Upload images and wire into LoadImage + TextEncodeQwenImage21 + BatchImagesNode
        base_id = self._next_free_id(workflow)
        image_ids: List[str] = []

        for idx, filepath in enumerate(images):
            filename = _upload_one(filepath, client)
            load_node = f"{base_id + idx}"
            image_ids.append(load_node)

            # LoadImage
            workflow[load_node] = {
                "inputs": {"image": filename},
                "class_type": "LoadImage",
                "_meta": {"title": "Edit Image"},
            }

            # Wire into TextEncodeQwenImage21: images.image_N
            te_node = "459:474"
            set_node_input(workflow, te_node, f"images.image_{idx + 1}",
                           [load_node, 0])

            # Wire into BatchImagesNode: images.image{N-1}
            batch_node = "459:485"
            set_node_input(workflow, batch_node, f"images.image{idx}",
                           [load_node, 0])



        gen_result = client.generate(workflow, max_wait=max_wait)
        out_path, size = _download_first_image(client, gen_result, output_path)

        return WorkflowResult(
            prompt_id=gen_result.prompt_id,
            workflow_filename=self.WORKFLOW,
            local_output_path=out_path,
            size_bytes=size,
        )

    @staticmethod
    def _next_free_id(workflow: Dict[str, Any]) -> int:
        """Find next available node ID."""
        max_id = 0
        for nid in workflow.keys():
            parts = nid.split(":")
            try:
                max_id = max(max_id, int(parts[0]))
            except (ValueError, IndexError):
                pass
        return max_id + 1000
