"""Unit tests for comfy.pika_h3 (PikaH3Ref2VAAdapter).

ComfyUI не требуется: client подменяется фейком, проверяется только
сборка workflow JSON и валидация лимитов.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from comfy.exceptions import ComfyWorkflowError
from comfy.pika_h3 import PikaH3Ref2VAAdapter
from comfy.workflow import load_workflow


class _FakeUploadResult:
    def __init__(self, filename: str) -> None:
        self.filename = filename
        self.subfolder = ""


class _FakeVideoRef:
    filename = "fake.mp4"
    subfolder = ""
    output_type = "output"


class _FakeGenerationResult:
    prompt_id = "fake-prompt-id"
    video_refs = [_FakeVideoRef()]
    image_refs: list = []


class FakeComfyClient:
    """Мини-фейк ComfyClient: пишет workflow и возвращает фиктивный mp4."""

    def __init__(self) -> None:
        self.sent_workflow: dict = {}
        self.uploaded: list[str] = []

    def upload_image(self, filepath, overwrite: bool = False):
        self.uploaded.append(str(filepath))
        return _FakeUploadResult("up_" + Path(filepath).name)

    def generate(self, workflow, prompt_id=None, max_wait: float = 600.0):
        self.sent_workflow = workflow
        return _FakeGenerationResult()

    def download_video(self, ref, destination):
        dest = Path(destination)
        dest.write_bytes(b"x" * 100)
        return dest


class TestPikaH3Ref2VAWorkflow(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.client = FakeComfyClient()
        self.adapter = PikaH3Ref2VAAdapter()

    def _make_files(self, n_images: int = 0, n_audios: int = 0):
        d = Path(self.tmp.name)
        images = []
        for i in range(n_images):
            p = d / f"img_{i}.png"
            p.write_bytes(b"png")
            images.append(p)
        audios = []
        for i in range(n_audios):
            p = d / f"aud_{i}.wav"
            p.write_bytes(b"wav")
            audios.append(p)
        return images, audios

    def _generate(self, out_name: str = "out.mp4", **kwargs):
        out = Path(self.tmp.name) / out_name
        return self.adapter.generate(
            prompt=kwargs.pop("prompt", "test prompt"),
            client=self.client,
            output_path=str(out),
            **kwargs,
        )

    # ------------------------------------------------------------------

    def test_t2v_no_refs(self):
        """0 картинок и 0 аудио — text-to-video, demo-референсы вычищены."""
        self._generate()
        wf = self.client.sent_workflow
        ref_inputs = wf["136"]["inputs"]
        self.assertFalse(
            any(k.startswith(("ref_images.ref_image_", "ref_audios.ref_audio_"))
                for k in ref_inputs),
            f"Лишние ref-входы: {list(ref_inputs)}",
        )
        # Статические входы ноды сохранены
        self.assertEqual(ref_inputs["ref_image_size"], "match")
        self.assertIn("vae", ref_inputs)
        self.assertIn("audio_vae", ref_inputs)
        # Demo-узлы исходного JSON удалены
        self.assertNotIn("149", wf)
        self.assertNotIn("150", wf)
        self.assertEqual(self.client.uploaded, [])

    def test_single_image(self):
        """Одна картинка подключается как ref_image_0."""
        images, _ = self._make_files(n_images=1)
        self._generate(images=images)
        wf = self.client.sent_workflow
        ref_inputs = wf["136"]["inputs"]
        self.assertIn("ref_images.ref_image_0", ref_inputs)
        self.assertNotIn("ref_images.ref_image_1", ref_inputs)
        link = ref_inputs["ref_images.ref_image_0"]
        self.assertEqual(wf[link[0]]["class_type"], "LoadImage")
        self.assertEqual(link[1], 0)

    def test_nine_images(self):
        """Максимум 9 картинок — все слоты ref_image_0..8 заняты."""
        images, _ = self._make_files(n_images=9)
        self._generate(images=images)
        wf = self.client.sent_workflow
        ref_inputs = wf["136"]["inputs"]
        for i in range(9):
            self.assertIn(f"ref_images.ref_image_{i}", ref_inputs)
        self.assertNotIn("ref_images.ref_image_9", ref_inputs)
        load_nodes = [v for v in wf.values() if v["class_type"] == "LoadImage"]
        self.assertEqual(len(load_nodes), 9)
        self.assertEqual(len(self.client.uploaded), 9)

    def test_three_audios(self):
        """Максимум 3 аудио — слоты ref_audio_0..2, узлы LoadAudio."""
        _, audios = self._make_files(n_audios=3)
        self._generate(audios=audios)
        wf = self.client.sent_workflow
        ref_inputs = wf["136"]["inputs"]
        for j in range(3):
            self.assertIn(f"ref_audios.ref_audio_{j}", ref_inputs)
            link = ref_inputs[f"ref_audios.ref_audio_{j}"]
            self.assertEqual(wf[link[0]]["class_type"], "LoadAudio")
        self.assertNotIn("ref_audios.ref_audio_3", ref_inputs)
        self.assertEqual(len(self.client.uploaded), 3)

    def test_images_and_audios_combined(self):
        """Смешанная конфигурация: 2 картинки + 1 аудио."""
        images, audios = self._make_files(n_images=2, n_audios=1)
        self._generate(images=images, audios=audios)
        wf = self.client.sent_workflow
        ref_inputs = wf["136"]["inputs"]
        self.assertIn("ref_images.ref_image_0", ref_inputs)
        self.assertIn("ref_images.ref_image_1", ref_inputs)
        self.assertIn("ref_audios.ref_audio_0", ref_inputs)
        self.assertNotIn("ref_images.ref_image_2", ref_inputs)
        self.assertNotIn("ref_audios.ref_audio_1", ref_inputs)

    def test_too_many_images_raises(self):
        images, _ = self._make_files(n_images=10)
        with self.assertRaises(ComfyWorkflowError) as ctx:
            self._generate(images=images)
        self.assertIn("9", str(ctx.exception))
        # Ничего не загружено — валидация до upload
        self.assertEqual(self.client.uploaded, [])

    def test_too_many_audios_raises(self):
        _, audios = self._make_files(n_audios=4)
        with self.assertRaises(ComfyWorkflowError) as ctx:
            self._generate(audios=audios)
        self.assertIn("3", str(ctx.exception))
        self.assertEqual(self.client.uploaded, [])

    def test_prompt_duration_seed_aspect(self):
        """Базовые подстановки: промпт, длительность, seed, aspect, megapixels."""
        self._generate(duration=7.5, portrait=True, megapixels=0.3, seed=42)
        wf = self.client.sent_workflow
        self.assertEqual(wf["138"]["inputs"]["value"], "test prompt")
        self.assertEqual(wf["132"]["inputs"]["value"], 7.5)
        self.assertEqual(wf["129"]["inputs"]["noise_seed"], 42)
        self.assertEqual(wf["115"]["inputs"]["aspect_ratio"],
                         "9:16 (Portrait Widescreen)")
        self.assertEqual(wf["115"]["inputs"]["megapixels"], 0.3)

    def test_seed_random_when_none(self):
        self._generate(seed=None)
        seed = self.client.sent_workflow["129"]["inputs"]["noise_seed"]
        self.assertIsInstance(seed, int)
        self.assertTrue(0 <= seed < 2**32)

    def test_megapixels_default_kept(self):
        """Без megapixels значение из workflow не трогаем."""
        original = load_workflow(self.adapter.WORKFLOW)
        self._generate()
        self.assertEqual(
            self.client.sent_workflow["115"]["inputs"]["megapixels"],
            original["115"]["inputs"]["megapixels"],
        )

    def test_default_aspect_landscape(self):
        self._generate()
        self.assertEqual(self.client.sent_workflow["115"]["inputs"]["aspect_ratio"],
                         "16:9 (Widescreen)")

    def test_result_fields(self):
        result = self._generate()
        self.assertEqual(result.prompt_id, "fake-prompt-id")
        self.assertEqual(result.workflow_filename, self.adapter.WORKFLOW)
        self.assertTrue(result.local_output_path)
        self.assertEqual(result.size_bytes, 100)

    def test_node_ids_do_not_collide(self):
        """Созданные LoadImage/LoadAudio не перекрывают существующие узлы."""
        images, audios = self._make_files(n_images=9, n_audios=3)
        self._generate(images=images, audios=audios)
        wf = self.client.sent_workflow
        base_ids = set(load_workflow(self.adapter.WORKFLOW).keys())
        new_ids = [k for k in wf if k not in base_ids]
        self.assertEqual(len(new_ids), 12)
        self.assertEqual(len(set(new_ids)), 12)


if __name__ == "__main__":
    unittest.main()