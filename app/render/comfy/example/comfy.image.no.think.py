#!/usr/bin/env python3
"""Example: Qwen Image T2I (no-think mode).

Usage:
    python comfy/image.no.think.py --prompt "A minimalist cyan title card" --output title.png

Requires COMFY_URL environment variable or --comfy-url flag.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Ensure project root is on sys.path when running this script directly.
_PKG = Path(__file__).resolve().parent.parent.parent
if str(_PKG) not in sys.path:
    sys.path.insert(0, str(_PKG))

from comfy import (
    ComfyClient,
    QwenT2INoThinkAdapter,
    ComfyError,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Qwen Image 2.1 Turbo — Text to Image (no-think mode)"
    )
    parser.add_argument("--prompt", required=True, help="Image description")
    parser.add_argument("--output", default=None, help="Output file path")
    parser.add_argument("--aspect-ratio", default=None, help="Aspect ratio override")
    parser.add_argument("--seed", type=int, default=None, help="Random seed")
    parser.add_argument("--comfy-url", default=None, help="ComfyUI URL")
    args = parser.parse_args()

    client = ComfyClient(url=args.comfy_url)
    try:
        adapter = QwenT2INoThinkAdapter()
        result = adapter.generate(
            prompt=args.prompt,
            client=client,
            aspect_ratio=args.aspect_ratio,
            seed=args.seed,
            output_path=args.output,
        )
        print(f"Prompt ID: {result.prompt_id}")
        print(f"Output:    {result.local_output_path}")
        print(f"Size:      {result.size_bytes} bytes")
        return 0
    except ComfyError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
