"""Интеграционные тесты PikaH3Ref2VAAdapter против живого ComfyUI.

Требования:
- доступный ComfyUI (``COMFY_URL`` или дефолт ``http://192.168.2.70:8188``);
- в input должны лежать ассеты: ``ref_subject_station.png`` (сцена),
  ``ref_pilot_profile.png`` (персонаж), ``woman-004.wav`` (голос);
- ``ffmpeg``/``ffprobe`` в PATH (для подгонки аудио под длительность клипа).

Если сервер или ассеты недоступны — тесты пропускаются (skip).

Запуск:
    cd docker/render
    python3 -m pytest comfy/tests/test_pika_h3_live.py -v -s

Результаты (mp4) сохраняются в каталог из ``PIKA_TEST_OUT``
(по умолчанию ``/tmp/pika_tests/out``).

Параметры генерации специально «дешёвые»: 0.3 Мпикселя и ~1 секунда
(39 кадров при 24 fps), чтобы прогон был быстрым.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import requests

from comfy.client import ComfyClient
from comfy.pika_h3 import PikaH3Ref2VAAdapter

COMFY_URL = os.environ.get("COMFY_URL_LIVE", "http://192.168.2.70:8188")
OUT_DIR = Path(os.environ.get("PIKA_TEST_OUT", "/tmp/pika_tests/out"))

# Ассеты в input ComfyUI
SCENE_IMAGE = "ref_subject_station.png"
CHARACTER_IMAGE = "ref_pilot_profile.png"
VOICE_AUDIO = "woman-004.wav"

# Дешёвая генерация: 0.3 Мп, ~1 с
MEGAPIXELS = 0.3
DURATION = 1.0
# Длительность клипа по формуле узла 131 workflow: 39 кадров / 24 fps
CLIP_SECONDS = 39 / 24  # 1.625 с

MAX_WAIT = 900.0


def _server_available() -> bool:
    try:
        r = requests.get(f"{COMFY_URL}/system_stats", timeout=5)
        return r.status_code == 200
    except requests.RequestException:
        return False


def _server_has_inputs(names: list[str]) -> bool:
    """Все ли файлы лежат в input ComfyUI."""
    try:
        r = requests.get(f"{COMFY_URL}/object_info/LoadImage", timeout=10)
        images = set(r.json()["LoadImage"]["input"]["required"]["image"][0])
        r = requests.get(f"{COMFY_URL}/object_info/LoadAudio", timeout=10)
        audios = set(r.json()["LoadAudio"]["input"]["required"]["audio"][1]["options"])
    except (requests.RequestException, KeyError, IndexError):
        return False
    return all(n in images for n in names if n.endswith(".png")) and \
        all(n in audios for n in names if n.endswith(".wav"))


def _download_input(filename: str, dest: Path) -> None:
    url = f"{COMFY_URL}/view?filename={filename}&type=input"
    r = requests.get(url, timeout=30)
    r.raise_for_status()
    dest.write_bytes(r.content)


def _make_voice_ref(src: Path, dest: Path) -> None:
    """Обрезать аудио под длительность клипа (ffmpeg)."""
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src),
         "-t", f"{CLIP_SECONDS}", "-ar", "24000", "-ac", "1", str(dest)],
        check=True,
    )


@pytest.fixture(scope="module")
def assets_dir(tmp_path_factory) -> Path:
    """Скачать ассеты с сервера и подготовить аудио-референс."""
    if not _server_available():
        pytest.skip(f"ComfyUI недоступен: {COMFY_URL}")
    if not _server_has_inputs([SCENE_IMAGE, CHARACTER_IMAGE, VOICE_AUDIO]):
        pytest.skip(f"В input ComfyUI нет нужных ассетов: "
                    f"{SCENE_IMAGE}, {CHARACTER_IMAGE}, {VOICE_AUDIO}")
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg не найден в PATH")

    d = tmp_path_factory.mktemp("pika_assets")
    _download_input(SCENE_IMAGE, d / "scene.png")
    _download_input(CHARACTER_IMAGE, d / "character.png")
    _download_input(VOICE_AUDIO, d / "voice_full.wav")
    _make_voice_ref(d / "voice_full.wav", d / "voice_ref.wav")
    return d


@pytest.fixture(scope="module")
def client() -> ComfyClient:
    c = ComfyClient(COMFY_URL)
    yield c
    c.close()


@pytest.fixture(scope="module")
def adapter() -> PikaH3Ref2VAAdapter:
    return PikaH3Ref2VAAdapter()


def _run(adapter, client, assets_dir, name, *, images=(), audios=(), prompt=""):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"{name}.mp4"
    result = adapter.generate(
        prompt=prompt,
        client=client,
        images=list(images),
        audios=list(audios),
        duration=DURATION,
        megapixels=MEGAPIXELS,
        seed=1234,  # детерминированность прогонов
        output_path=str(out),
        max_wait=MAX_WAIT,
    )
    assert out.is_file(), f"Файл не создан: {out}"
    assert out.stat().st_size > 10_000, f"Слишком маленький вывод: {out}"
    print(f"\n[{name}] -> {out} ({out.stat().st_size} bytes, "
          f"prompt_id={result.prompt_id})")
    return out


class TestPikaH3Live:
    """Живые прогоны Pika H3 REF2VA (0.3 Мп, ~1 с)."""

    def test_01_text_to_video(self, adapter, client, assets_dir):
        """Режим text-to-video: ни картинок, ни аудио."""
        _run(
            adapter, client, assets_dir, "test01_t2v",
            prompt=(
                "A slow aerial shot over a futuristic city at dusk, "
                "neon lights flickering on between the towers, "
                "cinematic wide angle."
            ),
        )

    def test_02_one_image_to_video(self, adapter, client, assets_dir):
        """Одна картинка без аудио: image & prompt to video."""
        _run(
            adapter, client, assets_dir, "test02_img1",
            images=[assets_dir / "character.png"],
            prompt=(
                "The pilot from <Picture 1> slowly turns their head "
                "toward the camera, the orange visor glow catching "
                "the light. Static close-up shot."
            ),
        )

    def test_03_two_images_scene_and_character(self, adapter, client, assets_dir):
        """Две картинки: сцена и персонаж."""
        _run(
            adapter, client, assets_dir, "test03_img2",
            images=[assets_dir / "character.png", assets_dir / "scene.png"],
            prompt=(
                "The pilot of <Picture 1> walks into the hangar bay of "
                "<Picture 2> and stops on the catwalk, looking up at "
                "the ribbed white-metal ceiling. One continuous slow "
                "tracking shot, warm orange strip lights."
            ),
        )

    def test_04_image_and_audio(self, adapter, client, assets_dir):
        """Одна картинка + один звук (аудио обрезано под длительность клипа)."""
        _run(
            adapter, client, assets_dir, "test04_img1_aud1",
            images=[assets_dir / "character.png"],
            audios=[assets_dir / "voice_ref.wav"],
            prompt=(
                "The pilot from <Picture 1> speaks directly to the "
                "camera, subtle head movements, soft speech, static "
                "medium shot."
            ),
        )