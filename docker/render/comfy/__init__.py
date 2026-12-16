"""Comfy — Python library for deterministic ComfyUI workflow execution.

Public API
----------
- ``ComfyClient`` — low-level ComfyUI HTTP client.
- ``QwenT2IAdapter``, ``QwenT2INoThinkAdapter``, ``QwenEditAdapter`` —
  Qwen Image 2.1 Turbo adapters.
- ``LTXT2VAdapter``, ``LTXI2VAdapter``, ``LTXFLF2VAdapter`` —
  LTX-2.5 video adapters.
- ``WorkflowResult`` — result of a workflow execution.

Example
-------
.. code-block:: python

    from comfy import ComfyClient, QwenT2IAdapter, LTXI2VAdapter

    client = ComfyClient()  # reads COMFY_URL from env

    qwen = QwenT2IAdapter()
    result = qwen.generate(
        prompt="A sunset over mountains",
        client=client,
        output_path="output/sunset.png",
    )
    print(f"Saved to {result.local_output_path}")
"""

from comfy.client import ComfyClient, GenerationResult, OutputImageRef, OutputVideoRef
from comfy.exceptions import (
    ComfyError,
    ComfyConfigError,
    ComfyFileError,
    ComfyServerError,
    ComfyTimeoutError,
    ComfyWorkflowError,
)
from comfy.workflow import (
    QwenT2IAdapter,
    QwenT2INoThinkAdapter,
    QwenEditAdapter,
    WorkflowResult,
)
from comfy.ltx_video import (
    LTXT2VAdapter,
    LTXI2VAdapter,
    LTXFLF2VAdapter,
)
from comfy.pika_h3 import PikaH3Ref2VAAdapter

__all__ = [
    # Client
    "ComfyClient",
    "GenerationResult",
    "OutputImageRef",
    "OutputVideoRef",
    # Adapters
    "QwenT2IAdapter",
    "QwenT2INoThinkAdapter",
    "QwenEditAdapter",
    "LTXT2VAdapter",
    "LTXI2VAdapter",
    "LTXFLF2VAdapter",
    "PikaH3Ref2VAAdapter",
    # Result
    "WorkflowResult",
    # Exceptions
    "ComfyError",
    "ComfyConfigError",
    "ComfyFileError",
    "ComfyServerError",
    "ComfyTimeoutError",
    "ComfyWorkflowError",
]
