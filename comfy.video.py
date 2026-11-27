#!/usr/bin/env python3

import json
import sys
import time
import uuid
from pathlib import Path

import requests

COMFY_URL = "http://127.0.0.1:8188"

SCRIPT_DIR = Path(__file__).resolve().parent
WORKFLOW_FILE = SCRIPT_DIR / "video_ltx2_5_i2v.json"

IMAGE_NODE_ID = "395"
PROMPT_NODE_ID = "398:376"
DURATION_NODE_ID = "398:362"
FPS_NODE_ID = "398:361"
LENGTH_EXPRESSION_NODE_ID = "398:378"


def main():
    if len(sys.argv) != 4:
        print(
            f'Usage: {sys.argv[0]} "duration" "image.png" "prompt"'
        )
        sys.exit(1)

    try:
        duration = float(sys.argv[1])
    except ValueError:
        print(f"Invalid duration: {sys.argv[1]!r}")
        sys.exit(1)

    if duration <= 0:
        print("Duration must be greater than zero.")
        sys.exit(1)

    image_filename = sys.argv[2]
    prompt = sys.argv[3]

    if not WORKFLOW_FILE.is_file():
        print(f"Workflow not found: {WORKFLOW_FILE}")
        sys.exit(1)

    with WORKFLOW_FILE.open("r", encoding="utf-8") as f:
        workflow = json.load(f)

    try:
        fps = int(workflow[FPS_NODE_ID]["inputs"]["value"])
    except (KeyError, TypeError, ValueError):
        print(
            f"Cannot read integer FPS from workflow node {FPS_NODE_ID}."
        )
        sys.exit(1)

    if fps <= 0:
        print(f"Invalid workflow FPS: {fps}")
        sys.exit(1)

    # LTX video length is represented as frames.
    # The workflow adds one frame for the initial frame:
    # length = duration_frames + 1.
    duration_frames = round(duration * fps)

    # Set input image and prompt.
    workflow[IMAGE_NODE_ID]["inputs"]["image"] = image_filename
    workflow[PROMPT_NODE_ID]["inputs"]["value"] = prompt

    # The original workflow uses: a * fps + 1.
    # Pass the already calculated frame count instead,
    # avoiding integer-second truncation in PrimitiveInt.
    workflow[DURATION_NODE_ID]["inputs"]["value"] = duration_frames
    workflow[LENGTH_EXPRESSION_NODE_ID]["inputs"]["expression"] = "a + 1"

    effective_duration = duration_frames / fps

    print(f"Image:    {image_filename}")
    print(f"Duration: {duration:.3f} sec")
    print(f"FPS:      {fps}")
    print(f"Frames:   {duration_frames + 1}")
    if abs(effective_duration - duration) > 0.000001:
        print(
            f"Note: requested duration is quantized to "
            f"{effective_duration:.3f} sec ({duration_frames} intervals)."
        )

    client_id = str(uuid.uuid4())

    # Submit workflow.
    response = requests.post(
        f"{COMFY_URL}/prompt",
        json={
            "prompt": workflow,
            "client_id": client_id,
        },
        timeout=30,
    )
    response.raise_for_status()

    result = response.json()
    prompt_id = result["prompt_id"]

    print(f"Queued: {prompt_id}")
    print("Generating video...")

    # Wait for completion.
    while True:
        response = requests.get(
            f"{COMFY_URL}/history/{prompt_id}",
            timeout=30,
        )
        response.raise_for_status()

        history = response.json()

        if prompt_id in history:
            entry = history[prompt_id]

            if entry.get("status", {}).get("completed"):
                print("Generation completed.")

                # Определяем имя выходного файла из входного PNG
                out_basename = Path(image_filename).stem
                out_filename = f"{out_basename}.mp4"

                # SaveVideo (node 75) кладёт видео под "images" — список dict
                outputs = entry.get("outputs", {})
                images = outputs.get("75", {}).get("images", [])

                if not images:
                    print("[!] Видео не найдено в outputs.")
                    return

                video = images[0]
                filename = video["filename"]
                subfolder = video.get("subfolder", "")
                video_type = video.get("type", "output")

                print(f"Video: {video_type}/{subfolder}/{filename}")

                view_url = (
                    f"{COMFY_URL}/view?filename={filename}"
                    f"&subfolder={subfolder}&type={video_type}"
                )
                resp = requests.get(view_url, timeout=60)
                resp.raise_for_status()

                out_path = Path(out_filename).resolve()
                out_path.write_bytes(resp.content)
                print(f"Saved: {out_path}")

                return

        time.sleep(2)


if __name__ == "__main__":
    main()
