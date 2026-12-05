#!/usr/bin/env python3
"""Example: LTX-2.5 Image-to-Video.

Usage:
    python comfy/video.py --image start.png --prompt "The title flies into frame" --output result.mp4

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
    LTXI2VAdapter,
    ComfyError,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="LTX-2.5 — Image to Video"
    )
    parser.add_argument("--image", required=True, help="Start image")
    parser.add_argument("--prompt", required=True, help="Video description")
    parser.add_argument("--output", default=None, help="Output video path")
    parser.add_argument("--duration", type=float, default=5.0, help="Duration in seconds")
    parser.add_argument("--fps", type=int, default=25, help="Frame rate")
    parser.add_argument("--portrait", action="store_true", help="Vertical orientation (9:16)")
    parser.add_argument("--seed", type=int, default=None, help="Random seed")
    parser.add_argument("--comfy-url", default=None, help="ComfyUI URL")
    args = parser.parse_args()

    client = ComfyClient(url=args.comfy_url)
    try:
        adapter = LTXI2VAdapter()
        result = adapter.generate(
            image=args.image,
            prompt=args.prompt,
            client=client,
            duration=args.duration,
            fps=args.fps,
            portrait=getattr(args, "portrait", False),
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
