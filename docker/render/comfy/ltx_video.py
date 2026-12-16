"""LTX-2.5 video adapters.

Workflows:
- T2V:  ``video_ltx2_5_t2v.json``
- I2V:  ``video_ltx2_5_i2v.json``
- FLF2V: ``video_ltx2_5_flf2v.json``
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Optional, Sequence

from comfy.client import ComfyClient


def _duration_to_frames(duration: float, fps: int) -> int:
    """Convert duration (seconds) to an odd number of frames.

    Rounds *up* to the next integer, and ensures the result is odd
    (LTX-2.5 requires an odd frame count).
    """
    frames = math.ceil(duration * fps)
    if frames % 2 == 0:
        frames += 1
    return frames


from comfy.exceptions import ComfyWorkflowError
from comfy.workflow import (
    WorkflowResult,
    load_workflow,
    set_node_input,
    resolve_seed,
    _upload_one,
    _download_first_image,
)

# ------------------------------------------------------------------
# T2V
# ------------------------------------------------------------------

_T2V_WF = "video_ltx2_5_t2v.json"

_T2V_PROMPT = "405:376"
_T2V_DURATION = "405:362"
_T2V_FPS = "405:361"
_T2V_SEED = "405:339"


class LTXT2VAdapter:
    """Text-to-video for LTX-2.5.

    Workflow: ``video_ltx2_5_t2v.json``

    Adjustable inputs:
    - Node ``405:376`` (PrimitiveStringMultiline) ``value`` — prompt.
    - Node ``409`` (ResolutionSelector) ``aspect_ratio``.
    - Node ``405:362`` (PrimitiveInt) ``value`` — duration in frames (odd).
    - Node ``405:361`` (PrimitiveInt) ``value`` — frame rate.
    - Node ``405:339`` (RandomNoise) ``noise_seed``.
    """

    WORKFLOW = _T2V_WF
    ASPECT_NODE = "409"
    ASPECT_H = "16:9 (Widescreen)"
    ASPECT_V = "9:16 (Portrait Widescreen)"

    def generate(
        self,
        prompt: str,
        client: ComfyClient,
        duration: float = 5.0,
        fps: int = 25,
        portrait: bool = False,
        seed: Optional[int] = None,
        output_path: Optional[str] = None,
        max_wait: float = 1800.0,
    ) -> WorkflowResult:
        workflow = load_workflow(self.WORKFLOW)

        set_node_input(workflow, _T2V_PROMPT, "value", prompt, workflow_name=self.WORKFLOW)
        set_node_input(workflow, _T2V_DURATION, "value", _duration_to_frames(duration, fps), workflow_name=self.WORKFLOW)
        set_node_input(workflow, _T2V_FPS, "value", fps, workflow_name=self.WORKFLOW)
        set_node_input(workflow, self.ASPECT_NODE, "aspect_ratio",
                       self.ASPECT_V if portrait else self.ASPECT_H, workflow_name=self.WORKFLOW)

        set_node_input(workflow, _T2V_SEED, "noise_seed", resolve_seed(seed), workflow_name=self.WORKFLOW)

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
# I2V
# ------------------------------------------------------------------

_I2V_WF = "video_ltx2_5_i2v.json"

_I2V_IMAGE_NODE = "395"
_I2V_PROMPT = "398:376"
_I2V_DURATION = "398:362"
_I2V_FPS = "398:361"
_I2V_SEED = "398:339"


class LTXI2VAdapter:
    """Image-to-video for LTX-2.5.

    Workflow: ``video_ltx2_5_i2v.json``

    Adjustable inputs:
    - Node ``395`` (LoadImage) ``image`` — start image.
    - Node ``403`` (ResolutionSelector) ``aspect_ratio``.
    - Node ``398:376`` (PrimitiveStringMultiline) ``value`` — prompt.
    - Node ``398:362`` (PrimitiveInt) ``value`` — duration in frames (odd).
    - Node ``398:361`` (PrimitiveInt) ``value`` — frame rate.
    - Node ``398:339`` (RandomNoise) ``noise_seed``.
    """

    WORKFLOW = _I2V_WF
    ASPECT_NODE = "403"
    ASPECT_H = "16:9 (Widescreen)"
    ASPECT_V = "9:16 (Portrait Widescreen)"

    def generate(
        self,
        image: str | Path,
        prompt: str,
        client: ComfyClient,
        duration: float = 5.0,
        fps: int = 25,
        portrait: bool = False,
        seed: Optional[int] = None,
        output_path: Optional[str] = None,
        max_wait: float = 1800.0,
    ) -> WorkflowResult:
        workflow = load_workflow(self.WORKFLOW)

        filename = _upload_one(image, client)
        set_node_input(workflow, _I2V_IMAGE_NODE, "image", filename, workflow_name=self.WORKFLOW)

        set_node_input(workflow, _I2V_PROMPT, "value", prompt, workflow_name=self.WORKFLOW)
        set_node_input(workflow, _I2V_DURATION, "value", _duration_to_frames(duration, fps), workflow_name=self.WORKFLOW)
        set_node_input(workflow, _I2V_FPS, "value", fps, workflow_name=self.WORKFLOW)
        set_node_input(workflow, self.ASPECT_NODE, "aspect_ratio",
                       self.ASPECT_V if portrait else self.ASPECT_H, workflow_name=self.WORKFLOW)

        set_node_input(workflow, _I2V_SEED, "noise_seed", resolve_seed(seed), workflow_name=self.WORKFLOW)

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
# FLF2V — Fixed-frame-to-video (2 guided frames)
# ------------------------------------------------------------------

_FLF2V_WF = "video_ltx2_5_flf2v.json"

# Node IDs from video_ltx2_5_flf2v.json
_FLF2V_IMG1 = "31"         # LoadImage — first frame
_FLF2V_IMG2 = "39"         # LoadImage — last frame
_FLF2V_PROMPT = "251:252"  # PrimitiveStringMultiline
_FLF2V_DURATION = "251:198" # PrimitiveInt — Duration
_FLF2V_FPS = "251:205"      # PrimitiveInt — Frame Rate
_FLF2V_SEED = "251:196"     # RandomNoise


class LTXFLF2VAdapter:
    """Fixed-frame-to-video for LTX-2.5.

    Workflow: ``video_ltx2_5_flf2v.json``

    Uses exactly **2 guided frames** — a start image and an end image.
    The workflow JSON contains two ``LoadImage`` nodes (``31`` and ``39``)
    that are wired to two ``LTXVAddGuide`` nodes:
    - ``31`` → ``frame_idx=0`` (start frame)
    - ``39`` → ``frame_idx=-1`` (last frame)

    Usage::

        adapter = LTXFLF2VAdapter()
        adapter.generate(
            prompt="A star transforms",
            keyframes=[
                ("start.png", 0),
                ("end.png", -1),
            ],
            client=client,
            duration=2.0,
            fps=25,
        )
    """

    WORKFLOW = _FLF2V_WF
    MAX_KEYFRAMES = 2

    def generate(
        self,
        prompt: str,
        keyframes: Sequence[tuple[str | Path, int]],
        client: ComfyClient,
        duration: float = 5.0,
        fps: int = 24,
        seed: Optional[int] = None,
        output_path: Optional[str] = None,
        max_wait: float = 1800.0,
    ) -> WorkflowResult:
        keyframes = list(keyframes)
        if len(keyframes) < 1:
            raise ComfyWorkflowError("FLF2V requires at least 1 keyframe image.")
        if len(keyframes) > self.MAX_KEYFRAMES:
            raise ComfyWorkflowError(
                f"FLF2V supports exactly {self.MAX_KEYFRAMES} keyframe images "
                f"(start + end, got {len(keyframes)})."
            )

        # Validate unique frame indices
        frame_indices = [kf[1] for kf in keyframes]
        if len(frame_indices) != len(set(frame_indices)):
            raise ComfyWorkflowError(f"Duplicate frame indices: {frame_indices}")

        total_frames = _duration_to_frames(duration, fps)

        # Resolve -1 → last frame
        resolved = []
        for filepath, frame_idx in keyframes:
            actual = total_frames - 1 if frame_idx == -1 else frame_idx
            if actual < 0 or actual >= total_frames:
                raise ComfyWorkflowError(
                    f"Frame index {frame_idx} (resolved: {actual}) "
                    f"out of range [0, {total_frames - 1}]."
                )
            resolved.append((filepath, actual))

        # Sort ascending
        resolved.sort(key=lambda x: x[1])

        workflow = load_workflow(self.WORKFLOW)

        # Set static parameters
        set_node_input(workflow, _FLF2V_PROMPT, "value", prompt, workflow_name=self.WORKFLOW)
        set_node_input(workflow, _FLF2V_DURATION, "value", _duration_to_frames(duration, fps), workflow_name=self.WORKFLOW)
        set_node_input(workflow, _FLF2V_FPS, "value", fps, workflow_name=self.WORKFLOW)
        set_node_input(workflow, _FLF2V_SEED, "noise_seed", resolve_seed(seed), workflow_name=self.WORKFLOW)

        # Wire images into the two LoadImage nodes
        # Position 0 (sorted) = start frame → node 31
        # Position 1 (sorted) = end frame → node 39
        frame_map = {0: _FLF2V_IMG1, 1: _FLF2V_IMG2}
        for idx, (filepath, frame_idx) in enumerate(resolved):
            filename = _upload_one(filepath, client)
            node_id = frame_map[idx]
            set_node_input(workflow, node_id, "image", filename, workflow_name=self.WORKFLOW)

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
