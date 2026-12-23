"""Unit tests for Qwen adapters (QwenT2IAdapter, QwenT2INoThinkAdapter,
QwenEditAdapter) with a fake ComfyClient.

ComfyUI не требуется: проверяется только сборка workflow JSON,
валидация лимитов и поля WorkflowResult.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from comfy.exceptions import ComfyWorkflowError
from comfy.workflow import (
    QwenT2IAdapter,
    QwenT2INoThinkAdapter,
    QwenEditAdapter,
    load_workflow,
)


class _FakeUploadResult:
    def __init__(self, filename: str) -> None:
        self.filename = filename
        self.subfolder = ""


class _FakeImageRef:
    filename = "fake.png"
    subfolder = ""
    output_type = "output"


class FakeComfyClient:
    """Мини-фейк ComfyClient: пишет workflow и возвращает фиктивный png."""

    def __init__(self, with_image: bool = True) -> None:
        self.sent_workflow: dict = {}
        self.uploaded: list[str] = []
        self._with_image = with_image

    def upload_image(self, filepath, overwrite: bool = False):
        self.uploaded.append(str(filepath))
        return _FakeUploadResult("up_" + Path(filepath).name)

    def generate(self, workflow, prompt_id=None, max_wait: float = 600.0):
        self.sent_workflow = workflow

        class _Result:
            prompt_id = "fake-prompt-id"
            image_refs = [_FakeImageRef()] if self._with_image else []
            video_refs: list = []

        return _Result()

    def download_output(self, ref, destination):
        dest = Path(destination)
        dest.write_bytes(b"x" * 50)
        return dest


class _BaseAdapterTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _out(self, name: str = "out.png") -> str:
        return str(Path(self.tmp.name) / name)

    def _make_images(self, n: int) -> list[Path]:
        paths = []
        for i in range(n):
            p = Path(self.tmp.name) / f"img_{i}.png"
            p.write_bytes(b"png")
            paths.append(p)
        return paths


class TestQwenT2IAdapter(_BaseAdapterTest):
    def setUp(self) -> None:
        super().setUp()
        self.client = FakeComfyClient()
        self.adapter = QwenT2IAdapter()

    def test_prompt_goes_to_textgen_and_switch_on(self):
        self.adapter.generate(prompt="a cat", client=self.client,
                              output_path=self._out())
        wf = self.client.sent_workflow
        # Thinking-режим: промпт в TextGenerate, switch включён
        self.assertEqual(wf["459:471"]["inputs"]["prompt"], "a cat")
        self.assertEqual(wf["459:474"]["inputs"]["switch"], True)

    def test_aspect(self):
        self.adapter.generate(prompt="p", client=self.client, portrait=True,
                              output_path=self._out())
        self.assertEqual(
            self.client.sent_workflow["13"]["inputs"]["aspect_ratio"],
            "9:16 (Portrait Widescreen)",
        )

    def test_seed_fixed_and_random(self):
        self.adapter.generate(prompt="p", client=self.client, seed=42,
                              output_path=self._out())
        self.assertEqual(self.client.sent_workflow["459:488"]["inputs"]["noise_seed"], 42)

        self.adapter.generate(prompt="p", client=self.client, seed=None,
                              output_path=self._out("o2.png"))
        seed = self.client.sent_workflow["459:488"]["inputs"]["noise_seed"]
        self.assertIsInstance(seed, int)
        self.assertTrue(0 <= seed < 2**32)

    def test_result_fields(self):
        result = self.adapter.generate(prompt="p", client=self.client,
                                       output_path=self._out())
        self.assertEqual(result.prompt_id, "fake-prompt-id")
        self.assertEqual(result.workflow_filename, self.adapter.WORKFLOW)
        self.assertTrue(result.local_output_path)
        self.assertEqual(result.size_bytes, 50)

    def test_no_image_output_raises(self):
        client = FakeComfyClient(with_image=False)
        with self.assertRaises(ComfyWorkflowError):
            self.adapter.generate(prompt="p", client=client,
                                  output_path=self._out())


class TestQwenT2INoThinkAdapter(_BaseAdapterTest):
    def setUp(self) -> None:
        super().setUp()
        self.client = FakeComfyClient()
        self.adapter = QwenT2INoThinkAdapter()

    def test_prompt_goes_to_on_false_switch_off(self):
        self.adapter.generate(prompt="a dog", client=self.client,
                              output_path=self._out())
        wf = self.client.sent_workflow
        self.assertEqual(wf["459:474"]["inputs"]["switch"], False)
        self.assertEqual(wf["459:474"]["inputs"]["on_false"], "a dog")

    def test_uses_no_think_workflow(self):
        self.assertNotEqual(self.adapter.WORKFLOW, QwenT2IAdapter.WORKFLOW)
        self.assertIn("no-think", self.adapter.WORKFLOW)


class TestQwenEditAdapter(_BaseAdapterTest):
    def setUp(self) -> None:
        super().setUp()
        self.client = FakeComfyClient()
        self.adapter = QwenEditAdapter()

    def test_single_image_wiring(self):
        images = self._make_images(1)
        self.adapter.generate(prompt="edit it", images=images,
                              client=self.client, output_path=self._out())
        wf = self.client.sent_workflow
        te = wf["459:474"]["inputs"]
        batch = wf["459:485"]["inputs"]

        self.assertIn("images.image_1", te)
        self.assertNotIn("images.image_2", te)
        self.assertIn("images.image0", batch)
        self.assertNotIn("images.image1", batch)

        # Ссылка ведёт на созданный LoadImage с загруженным именем
        link = te["images.image_1"]
        load = wf[link[0]]
        self.assertEqual(load["class_type"], "LoadImage")
        self.assertEqual(load["inputs"]["image"], "up_img_0.png")
        self.assertEqual(link[1], 0)

    def test_two_images_wiring(self):
        images = self._make_images(2)
        self.adapter.generate(prompt="p", images=images,
                              client=self.client, output_path=self._out())
        wf = self.client.sent_workflow
        te = wf["459:474"]["inputs"]
        batch = wf["459:485"]["inputs"]
        self.assertIn("images.image_1", te)
        self.assertIn("images.image_2", te)
        self.assertNotIn("images.image_3", te)
        self.assertIn("images.image0", batch)
        self.assertIn("images.image1", batch)
        self.assertNotIn("images.image2", batch)
        self.assertEqual(len(self.client.uploaded), 2)

    def test_nine_images(self):
        images = self._make_images(9)
        self.adapter.generate(prompt="p", images=images,
                              client=self.client, output_path=self._out())
        wf = self.client.sent_workflow
        te = wf["459:474"]["inputs"]
        batch = wf["459:485"]["inputs"]
        for i in range(1, 10):
            self.assertIn(f"images.image_{i}", te)
            self.assertIn(f"images.image{i - 1}", batch)
        self.assertNotIn("images.image_10", te)
        self.assertNotIn("images.image9", batch)

    def test_prompt_goes_to_switch_on_false(self):
        images = self._make_images(1)
        self.adapter.generate(prompt="make blue", images=images,
                              client=self.client, output_path=self._out())
        self.assertEqual(
            self.client.sent_workflow["459:484"]["inputs"]["on_false"],
            "make blue",
        )

    def test_seed(self):
        images = self._make_images(1)
        self.adapter.generate(prompt="p", images=images, client=self.client,
                              seed=7, output_path=self._out())
        self.assertEqual(self.client.sent_workflow["459:504"]["inputs"]["noise_seed"], 7)

    def test_zero_images_raises(self):
        with self.assertRaises(ComfyWorkflowError):
            self.adapter.generate(prompt="p", images=[], client=self.client,
                                  output_path=self._out())

    def test_too_many_images_raises(self):
        images = self._make_images(10)
        with self.assertRaises(ComfyWorkflowError):
            self.adapter.generate(prompt="p", images=images,
                                  client=self.client, output_path=self._out())
        self.assertEqual(self.client.uploaded, [])  # валидация до upload

    def test_generated_node_ids_unique_and_disjoint(self):
        images = self._make_images(9)
        self.adapter.generate(prompt="p", images=images,
                              client=self.client, output_path=self._out())
        base = set(load_workflow(self.adapter.WORKFLOW).keys())
        wf = self.client.sent_workflow
        new_ids = [k for k in wf if k not in base]
        self.assertEqual(len(new_ids), 9)
        self.assertEqual(len(set(new_ids)), 9)


if __name__ == "__main__":
    unittest.main()