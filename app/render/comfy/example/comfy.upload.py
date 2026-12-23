#!/usr/bin/env python3
"""Example: Upload an image to ComfyUI.

Usage:
    python comfy/upload.py --file photo.png

Requires COMFY_URL environment variable or --comfy-url flag.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Ensure project root is on sys.path when running this script directly.
# The script lives at comfy/example/comfy.upload.py;
# the project root is two levels up (comfy/ → parent → grandparent).
# We add the grandparent so that `import comfy` resolves to the package.
_PKG = Path(__file__).resolve().parent.parent.parent
if str(_PKG) not in sys.path:
    sys.path.insert(0, str(_PKG))

from comfy import ComfyClient, ComfyError


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Upload a local image to ComfyUI input folder"
    )
    parser.add_argument("--file", required=True, help="Image file to upload")
    parser.add_argument("--comfy-url", default=None, help="ComfyUI URL")
    args = parser.parse_args()

    client = ComfyClient(url=args.comfy_url)
    try:
        result = client.upload_image(args.file)
        print(f"Uploaded: {args.file} → {result.filename} ({result.subfolder})")
        return 0
    except ComfyError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
