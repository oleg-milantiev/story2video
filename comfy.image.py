
#!/usr/bin/env python3

import json
import sys
import time
import uuid
from pathlib import Path

import requests

COMFY_URL = "http://127.0.0.1:8188"
WORKFLOW_FILE = Path(__file__).resolve().parent / "image_qwen_image_2_1_turbo_t2i.json"

PROMPT_NODE_ID = "459:471"


def main():
    if len(sys.argv) != 3:
        print(f'Usage: {sys.argv[0]} "filename.png" "prompt"')
        sys.exit(1)

    prompt = sys.argv[2]

    if not WORKFLOW_FILE.exists():
        print(f"Workflow not found: {WORKFLOW_FILE}")
        sys.exit(1)

    with WORKFLOW_FILE.open("r", encoding="utf-8") as f:
        workflow = json.load(f)

    # Set prompt for Qwen prompt rewriting node
    workflow[PROMPT_NODE_ID]["inputs"]["prompt"] = prompt

    client_id = str(uuid.uuid4())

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
    print("Generating...")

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

                for node_output in entry.get("outputs", {}).values():
                    for image in node_output.get("images", []):
                        subfolder = image.get("subfolder", "")
                        image_type = image.get("type", "output")
                        actual_filename = image["filename"]

                        print(
                            f"Image: {image_type}/{subfolder}/{actual_filename}"
                        )

                        # Скачиваем файл из ComfyUI и сохраняем с нужным именем
                        view_url = (
                            f"{COMFY_URL}/view?filename={actual_filename}"
                            f"&subfolder={subfolder}&type={image_type}"
                        )
                        resp = requests.get(view_url, timeout=60)
                        resp.raise_for_status()

                        out_path = Path(sys.argv[1]).resolve()
                        out_path.write_bytes(resp.content)
                        print(f"Saved: {out_path}")

                return

        time.sleep(2)


if __name__ == "__main__":
    main()
