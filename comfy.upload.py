#!/usr/bin/env python3

import json
import sys
from pathlib import Path

import requests

COMFY_URL = "http://127.0.0.1:8188"


def main():
    if len(sys.argv) != 2:
        print(f'Usage: {sys.argv[0]} "filename"')
        sys.exit(1)

    filepath = Path(sys.argv[1]).resolve()

    if not filepath.is_file():
        print(f"File not found: {filepath}")
        sys.exit(1)

    filename = filepath.name

    # Загружаем файл в ComfyUI через API
    with filepath.open("rb") as f:
        files = {"image": (filename, f, "application/octet-stream")}
        response = requests.post(
            f"{COMFY_URL}/upload/image",
            files=files,
            timeout=60,
        )

    response.raise_for_status()
    result = response.json()

    # ComfyUI возвращает имя файла в input/
    stored_name = result.get("name", filename)
    print(f"Uploaded: {filename} → input/{stored_name}")


if __name__ == "__main__":
    main()
