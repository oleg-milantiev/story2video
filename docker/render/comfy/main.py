#!/usr/bin/env python3
"""CLI entry point for the Comfy library.

Usage examples:
    python -m comfy image-t2i --prompt "A cat" --output cat.png
    python -m comfy image-t2i-no-think --prompt "A dog" --output dog.png
    python -m comfy image-edit --prompt "Make it red" --image before.png --image after.png --output edit.png
    python -m comfy video-t2v --prompt "A bird flies" --output bird.mp4
    python -m comfy video-i2v --image start.png --prompt "Fly higher" --output fly.mp4
    python -m comfy video-flf2v --image start.png --frame 0 --image end.png --frame -1 --prompt "Transition" --output transition.mp4
    python -m comfy upload --file photo.png
    python -m comfy download --prompt-id <prompt_id> --index 0 --output result.png
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Optional

# When run as `python -m comfy.main`, the package root (parent of comfy/)
# needs to be on sys.path so that `from comfy.client import ...` resolves.
_PKG_ROOT = Path(__file__).resolve().parent.parent
if str(_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(_PKG_ROOT))

from comfy.client import ComfyClient  # noqa: E402
from comfy.workflow import (  # noqa: E402
    QwenT2IAdapter,
    QwenT2INoThinkAdapter,
    QwenEditAdapter,
)
from comfy.ltx_video import (  # noqa: E402
    LTXT2VAdapter,
    LTXI2VAdapter,
    LTXFLF2VAdapter,
)
from comfy.exceptions import ComfyError  # noqa: E402


def _parse_keyframes(
    images: list[str], frames: list[int], action: str
) -> list[tuple[str, int]]:
    """Validate and build (filepath, frame_index) pairs from argparse results."""
    if len(images) != len(frames):
        print(
            f"Error: --image and --frame counts must match in {action}.",
            file=sys.stderr,
        )
        sys.exit(1)
    return list(zip(images, frames))


def cmd_image_t2i(args: argparse.Namespace) -> int:
    client = ComfyClient(url=args.comfy_url)
    try:
        adapter = QwenT2IAdapter()
        result = adapter.generate(
            prompt=args.prompt,
            client=client,
            portrait=getattr(args, "portrait", False),
            seed=getattr(args, "seed", None),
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


def cmd_image_t2i_no_think(args: argparse.Namespace) -> int:
    client = ComfyClient(url=args.comfy_url)
    try:
        adapter = QwenT2INoThinkAdapter()
        result = adapter.generate(
            prompt=args.prompt,
            client=client,
            portrait=getattr(args, "portrait", False),
            seed=getattr(args, "seed", None),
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


def cmd_image_edit(args: argparse.Namespace) -> int:
    client = ComfyClient(url=args.comfy_url)
    try:
        adapter = QwenEditAdapter()
        result = adapter.generate(
            prompt=args.prompt,
            images=args.image,
            client=client,
            seed=getattr(args, "seed", None),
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


def cmd_video_t2v(args: argparse.Namespace) -> int:
    client = ComfyClient(url=args.comfy_url)
    try:
        adapter = LTXT2VAdapter()
        result = adapter.generate(
            prompt=args.prompt,
            client=client,
            duration=args.duration,
            fps=args.fps,
            portrait=getattr(args, "portrait", False),
            seed=getattr(args, "seed", None),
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


def cmd_video_i2v(args: argparse.Namespace) -> int:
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
            seed=getattr(args, "seed", None),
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


def cmd_video_flf2v(args: argparse.Namespace) -> int:
    client = ComfyClient(url=args.comfy_url)
    try:
        keyframes = _parse_keyframes(args.image, args.frame, "video-flf2v")
        adapter = LTXFLF2VAdapter()
        result = adapter.generate(
            prompt=args.prompt,
            keyframes=keyframes,
            client=client,
            duration=args.duration,
            fps=args.fps,
            seed=getattr(args, "seed", None),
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


def cmd_upload(args: argparse.Namespace) -> int:
    client = ComfyClient(url=args.comfy_url)
    try:
        for filepath in args.file:
            result = client.upload_image(filepath)
            print(f"Uploaded: {filepath} → {result.filename} ({result.subfolder})")
        return 0
    except ComfyError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()


def cmd_download(args: argparse.Namespace) -> int:
    client = ComfyClient(url=args.comfy_url)
    try:
        history = client.get_history(args.prompt_id)
        outputs = history.get("outputs", {})

        idx = args.index
        # Find the node output index
        node_ids = list(outputs.keys())
        if idx < 0 or idx >= len(node_ids):
            print(
                f"Error: prompt {args.prompt_id} has {len(node_ids)} outputs, "
                f"index {idx} is out of range.",
                file=sys.stderr,
            )
            return 1

        node_id = node_ids[idx]
        node_out = outputs[node_id]

        # Try images first, then videos
        for img in node_out.get("images", []):
            ref = client.OutputImageRef(
                filename=img["filename"],
                subfolder=img.get("subfolder", ""),
                output_type=img.get("type", "output"),
            )
            dest = client.download_output(ref, args.output)
            print(f"Downloaded: {img['filename']} → {dest} ({dest.stat().st_size} bytes)")
            return 0

        for vid in node_out.get("videos", []):
            ref = client.OutputVideoRef(
                filename=vid["filename"],
                subfolder=vid.get("subfolder", ""),
                output_type=vid.get("type", "output"),
            )
            dest = client.download_video(ref, args.output)
            print(f"Downloaded: {vid['filename']} → {dest} ({dest.stat().st_size} bytes)")
            return 0

        print(
            f"Error: no image or video output found in node {node_id} "
            f"of prompt {args.prompt_id}.",
            file=sys.stderr,
        )
        return 1
    except ComfyError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="comfy",
        description="ComfyUI workflow execution tool",
    )
    parser.add_argument(
        "--comfy-url",
        default=None,
        help="ComfyUI base URL (overrides COMFY_URL env var)",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # --- image-t2i ---
    p_t2i = subparsers.add_parser("image-t2i", help="Qwen T2I")
    p_t2i.add_argument("--prompt", required=True, help="Image description")
    p_t2i.add_argument("--output", default=None, help="Output file path")
    p_t2i.add_argument("--portrait", action="store_true", help="Vertical orientation (9:16)")
    p_t2i.add_argument("--seed", type=int, default=None, help="Random seed")
    p_t2i.set_defaults(func=cmd_image_t2i)

    # --- image-t2i-no-think ---
    p_nt = subparsers.add_parser("image-t2i-no-think", help="Qwen T2I no-think")
    p_nt.add_argument("--prompt", required=True, help="Image description")
    p_nt.add_argument("--output", default=None, help="Output file path")
    p_nt.add_argument("--portrait", action="store_true", help="Vertical orientation (9:16)")
    p_nt.add_argument("--seed", type=int, default=None, help="Random seed")
    p_nt.set_defaults(func=cmd_image_t2i_no_think)

    # --- image-edit ---
    p_edit = subparsers.add_parser("image-edit", help="Qwen image edit")
    p_edit.add_argument("--prompt", required=True, help="Edit instruction")
    p_edit.add_argument(
        "--image",
        required=True,
        action="append",
        dest="image",
        help="Input image(s) — can be repeated (1–2 supported)",
    )
    p_edit.add_argument("--output", default=None, help="Output file path")
    p_edit.add_argument("--seed", type=int, default=None, help="Random seed")
    p_edit.set_defaults(func=cmd_image_edit)

    # --- video-t2v ---
    p_t2v = subparsers.add_parser("video-t2v", help="LTX-2.5 text-to-video")
    p_t2v.add_argument("--prompt", required=True, help="Video description")
    p_t2v.add_argument("--output", default=None, help="Output file path")
    p_t2v.add_argument("--duration", type=float, default=5.0, help="Duration in seconds")
    p_t2v.add_argument("--fps", type=int, default=25, help="Frame rate")
    p_t2v.add_argument("--portrait", action="store_true", help="Vertical orientation (9:16)")
    p_t2v.add_argument("--seed", type=int, default=None, help="Random seed")
    p_t2v.set_defaults(func=cmd_video_t2v)

    # --- video-i2v ---
    p_i2v = subparsers.add_parser("video-i2v", help="LTX-2.5 image-to-video")
    p_i2v.add_argument("--image", required=True, help="Start image")
    p_i2v.add_argument("--prompt", required=True, help="Video description")
    p_i2v.add_argument("--output", default=None, help="Output file path")
    p_i2v.add_argument("--duration", type=float, default=5.0, help="Duration in seconds")
    p_i2v.add_argument("--fps", type=int, default=25, help="Frame rate")
    p_i2v.add_argument("--portrait", action="store_true", help="Vertical orientation (9:16)")
    p_i2v.add_argument("--seed", type=int, default=None, help="Random seed")
    p_i2v.set_defaults(func=cmd_video_i2v)

    # --- video-flf2v ---
    p_flf = subparsers.add_parser(
        "video-flf2v", help="LTX-2.5 fixed-frame-to-video"
    )
    p_flf.add_argument("--prompt", required=True, help="Video description")
    p_flf.add_argument(
        "--image",
        required=True,
        action="append",
        dest="image",
        help="Keyframe image(s)",
    )
    p_flf.add_argument(
        "--frame",
        required=True,
        action="append",
        type=int,
        dest="frame",
        help="Frame index for each image (0=start, -1=end)",
    )
    p_flf.add_argument("--output", default=None, help="Output file path")
    p_flf.add_argument("--duration", type=float, default=5.0, help="Duration in seconds")
    p_flf.add_argument("--fps", type=int, default=24, help="Frame rate")
    p_flf.add_argument("--seed", type=int, default=None, help="Random seed")
    p_flf.set_defaults(func=cmd_video_flf2v)

    # --- upload ---
    p_upload = subparsers.add_parser("upload", help="Upload file to ComfyUI")
    p_upload.add_argument(
        "--file",
        required=True,
        action="append",
        dest="file",
        help="File(s) to upload",
    )
    p_upload.set_defaults(func=cmd_upload)

    # --- download ---
    p_download = subparsers.add_parser("download", help="Download output from ComfyUI")
    p_download.add_argument(
        "--prompt-id", required=True, help="Prompt ID from a previous run"
    )
    p_download.add_argument(
        "--index",
        type=int,
        default=0,
        help="Output index (0 = first output node)",
    )
    p_download.add_argument("--output", required=True, help="Output file path")
    p_download.set_defaults(func=cmd_download)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
