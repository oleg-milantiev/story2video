"""Unit tests for LTX-2.5 adapters (T2V, I2V, FLF2V) with a fake client.

ComfyUI не требуется: проверяются _duration_to_frames, подстановка
параметров в workflow, wiring картинок, валидация keyframes и
обработка отсутствия видео-вывода.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from comfy.exceptions import ComfyWorkflowError
from comfy.ltx_video import (
    _duration_to_frames,
    LTXT2VAdapter,
    LTXI2VAdapter,
    LTXFLF2VAdapter,
)


class _FakeUploadResult:
    def __init__(self, filename: str) -> None:
        self.filename = filename
        self.subfolder = ""


class _FakeVideoRef:
    filename = "fake.mp4"
    subfolder = ""
    output_type = "output"


class FakeComfyClient:
    """Мини-фейк ComfyClient: пишет workflow, отдаёт фиктивный mp4."""

    def __init__(self, with_video: bool = True) -> None:
        self.sent_workflow: dict = {}
        self.uploaded: list[str] = []
        self._with_video = with_video

    def upload_image(self, filepath, overwrite: bool = False):
        self.uploaded.append(str(filepath))
        return _FakeUploadResult("up_" + Path(filepath).name)

    def generate(self, workflow, prompt_id=None, max_wait: float = 600.0):
        self.sent_workflow = workflow

        class _Result:
            prompt_id = "fake-prompt-id"
            video_refs = [_FakeVideoRef()] if self._with_video else []
            image_refs: list = []

            @staticmethod
            def outputs_summary() -> str:
                return "outputs: пусто (fake)"

        return _Result()

    def download_video(self, ref, destination):
        dest = Path(destination)
        dest.write_bytes(b"x" * 77)
        return dest


class _BaseTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.client = FakeComfyClient()

    def _out(self, name: str = "out.mp4") -> str:
        return str(Path(self.tmp.name) / name)

    def _make_image(self, name: str = "img.png") -> Path:
        p = Path(self.tmp.name) / name
        p.write_bytes(b"png")
        return p


class TestDurationToFrames(unittest.TestCase):
    def test_exact_odd(self):
        # 1.0 с * 25 fps = 25 (нечётное) — без изменений
        self.assertEqual(_duration_to_frames(1.0, 25), 25)

    def test_even_rounds_up_to_odd(self):
        # 1.0 с * 24 fps = 24 (чётное) -> 25
        self.assertEqual(_duration_to_frames(1.0, 24), 25)

    def test_ceil_before_parity(self):
        # 0.5 с * 24 fps = 12 -> 13
        self.assertEqual(_duration_to_frames(0.5, 24), 13)

    def test_fractional_rounds_up(self):
        # 1.1 с * 25 fps = 27.5 -> ceil 28 (чёт) -> 29
        self.assertEqual(_duration_to_frames(1.1, 25), 29)

    def test_result_always_odd(self):
        for d in (0.1, 0.5, 1.0, 1.7, 2.3, 5.0):
            for fps in (24, 25):
                self.assertEqual(_duration_to_frames(d, fps) % 2, 1)


class TestLTXT2VAdapter(_BaseTest):
    def setUp(self) -> None:
        super().setUp()
        self.adapter = LTXT2VAdapter()

    def test_inputs_substituted(self):
        self.adapter.generate(prompt="a bird", client=self.client,
                              duration=2.0, fps=25, seed=42,
                              output_path=self._out())
        wf = self.client.sent_workflow
        self.assertEqual(wf["405:376"]["inputs"]["value"], "a bird")
        self.assertEqual(wf["405:362"]["inputs"]["value"], 51)  # 2.0*25=50 (чёт) -> 51
        self.assertEqual(wf["405:361"]["inputs"]["value"], 25)
        self.assertEqual(wf["405:339"]["inputs"]["noise_seed"], 42)

    def test_aspect_default_and_portrait(self):
        self.adapter.generate(prompt="p", client=self.client,
                              output_path=self._out())
        self.assertEqual(
            self.client.sent_workflow["409"]["inputs"]["aspect_ratio"],
            "16:9 (Widescreen)",
        )
        self.adapter.generate(prompt="p", client=self.client, portrait=True,
                              output_path=self._out("o2.mp4"))
        self.assertEqual(
            self.client.sent_workflow["409"]["inputs"]["aspect_ratio"],
            "9:16 (Portrait Widescreen)",
        )

    def test_seed_random_when_none(self):
        self.adapter.generate(prompt="p", client=self.client,
                              output_path=self._out())
        seed = self.client.sent_workflow["405:339"]["inputs"]["noise_seed"]
        self.assertIsInstance(seed, int)
        self.assertTrue(0 <= seed < 2**32)

    def test_result_fields(self):
        result = self.adapter.generate(prompt="p", client=self.client,
                                       output_path=self._out())
        self.assertEqual(result.prompt_id, "fake-prompt-id")
        self.assertEqual(result.workflow_filename, self.adapter.WORKFLOW)
        self.assertEqual(result.size_bytes, 77)

    def test_no_video_raises(self):
        client = FakeComfyClient(with_video=False)
        with self.assertRaises(ComfyWorkflowError):
            self.adapter.generate(prompt="p", client=client,
                                  output_path=self._out())


class TestLTXI2VAdapter(_BaseTest):
    def setUp(self) -> None:
        super().setUp()
        self.adapter = LTXI2VAdapter()

    def test_image_uploaded_and_wired(self):
        img = self._make_image()
        self.adapter.generate(image=img, prompt="motion", client=self.client,
                              output_path=self._out())
        wf = self.client.sent_workflow
        self.assertEqual(wf["395"]["inputs"]["image"], "up_img.png")
        self.assertEqual(self.client.uploaded, [str(img)])

    def test_inputs_substituted(self):
        img = self._make_image()
        self.adapter.generate(image=img, prompt="motion", client=self.client,
                              duration=1.0, fps=24, seed=5,
                              output_path=self._out())
        wf = self.client.sent_workflow
        self.assertEqual(wf["398:376"]["inputs"]["value"], "motion")
        self.assertEqual(wf["398:362"]["inputs"]["value"], 25)  # ceil(24)->25
        self.assertEqual(wf["398:361"]["inputs"]["value"], 24)
        self.assertEqual(wf["398:339"]["inputs"]["noise_seed"], 5)

    def test_aspect(self):
        img = self._make_image()
        self.adapter.generate(image=img, prompt="p", client=self.client,
                              portrait=True, output_path=self._out())
        self.assertEqual(
            self.client.sent_workflow["403"]["inputs"]["aspect_ratio"],
            "9:16 (Portrait Widescreen)",
        )


class TestLTXFLF2VAdapter(_BaseTest):
    def setUp(self) -> None:
        super().setUp()
        self.adapter = LTXFLF2VAdapter()

    def _keyframes(self):
        return (self._make_image("start.png"), self._make_image("end.png"))

    def test_single_keyframe_ok(self):
        start, _ = self._keyframes()
        self.adapter.generate(prompt="p", keyframes=[(start, 0)],
                              client=self.client, output_path=self._out())
        wf = self.client.sent_workflow
        self.assertEqual(wf["31"]["inputs"]["image"], "up_start.png")

    def test_two_keyframes_wired_by_position(self):
        start, end = self._keyframes()
        self.adapter.generate(
            prompt="p", keyframes=[(start, 0), (end, 10)],
            client=self.client, output_path=self._out(),
        )
        wf = self.client.sent_workflow
        self.assertEqual(wf["31"]["inputs"]["image"], "up_start.png")
        self.assertEqual(wf["39"]["inputs"]["image"], "up_end.png")

    def test_keyframes_sorted_by_index(self):
        """Порядок в списке не важен — сортировка по frame_idx."""
        start, end = self._keyframes()
        self.adapter.generate(
            prompt="p", keyframes=[(end, 10), (start, 0)],
            client=self.client, output_path=self._out(),
        )
        wf = self.client.sent_workflow
        self.assertEqual(wf["31"]["inputs"]["image"], "up_start.png")
        self.assertEqual(wf["39"]["inputs"]["image"], "up_end.png")

    def test_negative_index_resolves_to_last_frame(self):
        start, end = self._keyframes()
        # duration=1.0, fps=25 -> 25 кадров; -1 -> индекс 24
        self.adapter.generate(
            prompt="p", keyframes=[(start, 0), (end, -1)],
            client=self.client, duration=1.0, fps=25,
            output_path=self._out(),
        )
        # Проверяем косвенно: генерация прошла, оба файла загружены
        self.assertEqual(len(self.client.uploaded), 2)
        wf = self.client.sent_workflow
        self.assertEqual(wf["31"]["inputs"]["image"], "up_start.png")
        self.assertEqual(wf["39"]["inputs"]["image"], "up_end.png")

    def test_inputs_substituted(self):
        start, _ = self._keyframes()
        self.adapter.generate(prompt="morph", keyframes=[(start, 0)],
                              client=self.client, duration=2.0, fps=25,
                              seed=9, output_path=self._out())
        wf = self.client.sent_workflow
        self.assertEqual(wf["251:252"]["inputs"]["value"], "morph")
        self.assertEqual(wf["251:198"]["inputs"]["value"], 51)  # 2.0*25=50 -> 51
        self.assertEqual(wf["251:205"]["inputs"]["value"], 25)
        self.assertEqual(wf["251:196"]["inputs"]["noise_seed"], 9)

    def test_zero_keyframes_raises(self):
        with self.assertRaises(ComfyWorkflowError):
            self.adapter.generate(prompt="p", keyframes=[],
                                  client=self.client, output_path=self._out())

    def test_too_many_keyframes_raises(self):
        a = self._make_image("a.png")
        b = self._make_image("b.png")
        c = self._make_image("c.png")
        with self.assertRaises(ComfyWorkflowError):
            self.adapter.generate(
                prompt="p", keyframes=[(a, 0), (b, 5), (c, 10)],
                client=self.client, output_path=self._out(),
            )

    def test_duplicate_indices_raise(self):
        a = self._make_image("a.png")
        b = self._make_image("b.png")
        with self.assertRaises(ComfyWorkflowError):
            self.adapter.generate(
                prompt="p", keyframes=[(a, 3), (b, 3)],
                client=self.client, duration=1.0, fps=25,
                output_path=self._out(),
            )

    def test_out_of_range_index_raises(self):
        a = self._make_image("a.png")
        # 1.0с * 25fps = 25 кадров; индекс 25 вне [0, 24]
        with self.assertRaises(ComfyWorkflowError):
            self.adapter.generate(
                prompt="p", keyframes=[(a, 25)],
                client=self.client, duration=1.0, fps=25,
                output_path=self._out(),
            )

    def test_no_video_raises(self):
        a = self._make_image()
        client = FakeComfyClient(with_video=False)
        with self.assertRaises(ComfyWorkflowError):
            self.adapter.generate(prompt="p", keyframes=[(a, 0)],
                                  client=client, output_path=self._out())


if __name__ == "__main__":
    unittest.main()