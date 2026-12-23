"""Tests for CLI parsing and exit codes (with mocked client)."""

from __future__ import annotations

import io
import sys
from pathlib import Path
from unittest import TestCase, mock

# Ensure comfy package is importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from comfy.main import build_parser  # noqa: E402
from comfy.main import (  # noqa: E402
    _parse_keyframes,
)
from comfy import (  # noqa: E402
    ComfyClient,
    QwenT2IAdapter,
    QwenT2INoThinkAdapter,
    QwenEditAdapter,
    LTXT2VAdapter,
    LTXI2VAdapter,
    LTXFLF2VAdapter,
)


class TestParser(TestCase):
    """Verify CLI argument parsing for all commands."""

    def _get_parser(self) -> mock.MagicMock:
        parser = build_parser()
        return parser

    def test_image_t2i(self) -> None:
        parser = self._get_parser()
        args = parser.parse_args([
            "image-t2i",
            "--prompt", "A cat",
            "--output", "cat.png",
        ])
        self.assertEqual(args.command, "image-t2i")
        self.assertEqual(args.prompt, "A cat")
        self.assertEqual(args.output, "cat.png")
        self.assertTrue(hasattr(args, "func"))

    def test_image_t2i_no_think(self) -> None:
        parser = self._get_parser()
        args = parser.parse_args([
            "image-t2i-no-think",
            "--prompt", "A dog",
        ])
        self.assertEqual(args.command, "image-t2i-no-think")
        self.assertEqual(args.prompt, "A dog")

    def test_image_edit_multi(self) -> None:
        parser = self._get_parser()
        args = parser.parse_args([
            "image-edit",
            "--prompt", "Make it red",
            "--image", "before.png",
            "--image", "after.png",
        ])
        self.assertEqual(args.command, "image-edit")
        self.assertEqual(args.image, ["before.png", "after.png"])

    def test_video_t2v(self) -> None:
        parser = self._get_parser()
        args = parser.parse_args([
            "video-t2v",
            "--prompt", "A bird flies",
            "--duration", "3.5",
            "--fps", "30",
        ])
        self.assertEqual(args.command, "video-t2v")
        self.assertEqual(args.prompt, "A bird flies")
        self.assertAlmostEqual(args.duration, 3.5)
        self.assertEqual(args.fps, 30)

    def test_video_i2v(self) -> None:
        parser = self._get_parser()
        args = parser.parse_args([
            "video-i2v",
            "--image", "start.png",
            "--prompt", "Fly higher",
            "--duration", "4",
        ])
        self.assertEqual(args.command, "video-i2v")
        self.assertEqual(args.image, "start.png")

    def test_video_flf2v(self) -> None:
        parser = self._get_parser()
        args = parser.parse_args([
            "video-flf2v",
            "--prompt", "Transition",
            "--image", "start.png",
            "--frame", "0",
            "--image", "end.png",
            "--frame", "-1",
        ])
        self.assertEqual(args.command, "video-flf2v")
        self.assertEqual(args.image, ["start.png", "end.png"])
        self.assertEqual(args.frame, [0, -1])

    def test_upload(self) -> None:
        parser = self._get_parser()
        args = parser.parse_args([
            "upload",
            "--file", "photo.png",
        ])
        self.assertEqual(args.command, "upload")
        self.assertEqual(args.file, ["photo.png"])

    def test_download(self) -> None:
        parser = self._get_parser()
        args = parser.parse_args([
            "download",
            "--prompt-id", "abc-123",
            "--output", "result.png",
        ])
        self.assertEqual(args.command, "download")
        self.assertEqual(args.prompt_id, "abc-123")
        self.assertEqual(args.index, 0)

    def test_comfy_url_global(self) -> None:
        parser = self._get_parser()
        args = parser.parse_args([
            "--comfy-url", "http://custom:8188",
            "image-t2i",
            "--prompt", "A cat",
        ])
        self.assertEqual(args.comfy_url, "http://custom:8188")
        self.assertFalse(args.portrait)

    def test_portrait_flag(self) -> None:
        parser = self._get_parser()
        args = parser.parse_args([
            "image-t2i",
            "--prompt", "A cat",
            "--portrait",
        ])
        self.assertTrue(args.portrait)

    def test_missing_prompt(self) -> None:
        parser = self._get_parser()
        with self.assertRaises(SystemExit):
            parser.parse_args(["image-t2i"])


class TestParseKeyframes(TestCase):
    """Validate keyframe parsing from argparse results."""

    def test_valid_pairs(self) -> None:
        result = _parse_keyframes(
            ["a.png", "b.png"], [0, -1], "test"
        )
        self.assertEqual(result, [("a.png", 0), ("b.png", -1)])

    def test_count_mismatch(self) -> None:
        captured = io.StringIO()
        sys.stderr = captured
        try:
            with self.assertRaises(SystemExit):
                _parse_keyframes(["a.png"], [0, -1], "test")
            self.assertIn("must match", captured.getvalue())
        finally:
            sys.stderr = sys.__stderr__


class TestAdapterImports(TestCase):
    """All adapter classes are importable from the public API."""

    def test_qwen_t2i(self) -> None:
        from comfy import QwenT2IAdapter
        self.assertTrue(issubclass(QwenT2IAdapter, object))

    def test_qwen_no_think(self) -> None:
        from comfy import QwenT2INoThinkAdapter
        self.assertTrue(issubclass(QwenT2INoThinkAdapter, object))

    def test_qwen_edit(self) -> None:
        from comfy import QwenEditAdapter
        self.assertTrue(issubclass(QwenEditAdapter, object))

    def test_ltx_t2v(self) -> None:
        from comfy import LTXT2VAdapter
        self.assertTrue(issubclass(LTXT2VAdapter, object))

    def test_ltx_i2v(self) -> None:
        from comfy import LTXI2VAdapter
        self.assertTrue(issubclass(LTXI2VAdapter, object))

    def test_ltx_flf2v(self) -> None:
        from comfy import LTXFLF2VAdapter
        self.assertTrue(issubclass(LTXFLF2VAdapter, object))


class TestAdapterWorkflowNames(TestCase):
    """Each adapter references the correct workflow filename."""

    def test_qwen_t2i_workflow(self) -> None:
        self.assertEqual(
            QwenT2IAdapter.WORKFLOW,
            "image_qwen_image_2_1_turbo_t2i.json",
        )

    def test_qwen_no_think_workflow(self) -> None:
        self.assertEqual(
            QwenT2INoThinkAdapter.WORKFLOW,
            "image_qwen_image_2_1_turbo_t2i-no-think.json",
        )

    def test_qwen_edit_workflow(self) -> None:
        self.assertEqual(
            QwenEditAdapter.WORKFLOW,
            "image_qwen_image_2_1_turbo_image_edit.json",
        )

    def test_ltx_t2v_workflow(self) -> None:
        self.assertEqual(
            LTXT2VAdapter.WORKFLOW,
            "video_ltx2_5_t2v.json",
        )

    def test_ltx_i2v_workflow(self) -> None:
        self.assertEqual(
            LTXI2VAdapter.WORKFLOW,
            "video_ltx2_5_i2v.json",
        )

    def test_ltx_flf2v_workflow(self) -> None:
        self.assertEqual(
            LTXFLF2VAdapter.WORKFLOW,
            "video_ltx2_5_flf2v.json",
        )


class TestEditMaxImages(TestCase):
    """QwenEditAdapter respects the workflow-imposed image limit."""

    def test_max_images_is_nine(self) -> None:
        self.assertEqual(QwenEditAdapter.MAX_IMAGES, 9)


class TestFLF2VMaxKeyframes(TestCase):
    """LTXFLF2VAdapter respects the workflow-imposed keyframe limit."""

    def test_max_keyframes_is_two(self) -> None:
        self.assertEqual(LTXFLF2VAdapter.MAX_KEYFRAMES, 2)


