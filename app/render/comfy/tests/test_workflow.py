"""Tests for comfy.exceptions and workflow loading."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from unittest import TestCase, mock

from comfy.exceptions import (
    ComfyConfigError,
    ComfyError,
    ComfyFileError,
    ComfyServerError,
    ComfyTimeoutError,
    ComfyWorkflowError,
)
from comfy.workflow import (
    load_workflow,
    set_node_input,
    _resolve_workflow_path,
)


class TestExceptions(TestCase):
    """Verify exception class hierarchy."""

    def test_comfy_error_is_exception(self) -> None:
        self.assertTrue(issubclass(ComfyError, Exception))

    def test_subclasses_are_errors(self) -> None:
        for exc_cls in (
            ComfyConfigError,
            ComfyWorkflowError,
            ComfyServerError,
            ComfyTimeoutError,
            ComfyFileError,
        ):
            self.assertTrue(issubclass(exc_cls, ComfyError))


class TestResolveWorkflowPath(TestCase):
    """Workflow path must be relative to the package, not cwd."""

    def test_t2i_exists(self) -> None:
        path = _resolve_workflow_path("image_qwen_image_2_1_turbo_t2i.json")
        self.assertTrue(path.is_file())
        self.assertIn("pipeline", path.parts)

    def test_nonexistent(self) -> None:
        with self.assertRaises(ComfyWorkflowError):
            _resolve_workflow_path("does_not_exist.json")

    def test_unaffected_by_cwd(self) -> None:
        """Load a workflow even when cwd is completely unrelated."""
        with tempfile.TemporaryDirectory() as td:
            old_cwd = os.getcwd()
            try:
                os.chdir(td)
                path = _resolve_workflow_path(
                    "image_qwen_image_2_1_turbo_t2i.json"
                )
                self.assertTrue(path.is_file())
            finally:
                os.chdir(old_cwd)


class TestLoadWorkflow(TestCase):
    """Workflow loading returns a valid, deep-copied dict."""

    def test_load_t2i(self) -> None:
        wf = load_workflow("image_qwen_image_2_1_turbo_t2i.json")
        self.assertIsInstance(wf, dict)
        self.assertIn("13", wf)
        self.assertIn("459:474", wf)

    def test_load_t2i_no_think(self) -> None:
        wf = load_workflow("image_qwen_image_2_1_turbo_t2i-no-think.json")
        self.assertIsInstance(wf, dict)
        self.assertIn("13", wf)

    def test_load_image_edit(self) -> None:
        wf = load_workflow("image_qwen_image_2_1_turbo_image_edit.json")
        self.assertIsInstance(wf, dict)
        self.assertIn("470", wf)
        self.assertIn("508", wf)

    def test_load_t2v(self) -> None:
        wf = load_workflow("video_ltx2_5_t2v.json")
        self.assertIsInstance(wf, dict)
        self.assertIn("75", wf)

    def test_load_i2v(self) -> None:
        wf = load_workflow("video_ltx2_5_i2v.json")
        self.assertIsInstance(wf, dict)
        self.assertIn("395", wf)

    def test_load_flf2v(self) -> None:
        wf = load_workflow("video_ltx2_5_flf2v.json")
        self.assertIsInstance(wf, dict)
        self.assertIn("31", wf)
        self.assertIn("39", wf)

    def test_deep_copy_independence(self) -> None:
        """Mutating one load result must not affect another."""
        wf1 = load_workflow("image_qwen_image_2_1_turbo_t2i.json")
        wf2 = load_workflow("image_qwen_image_2_1_turbo_t2i.json")
        wf1["13"]["inputs"]["aspect_ratio"] = "MODIFIED"
        self.assertNotEqual(
            wf1["13"]["inputs"]["aspect_ratio"],
            wf2["13"]["inputs"]["aspect_ratio"],
        )


class TestSetNodeInput(TestCase):
    """Setting node inputs works correctly."""

    def test_existing_node(self) -> None:
        wf = {"42": {"inputs": {"value": 10}}}
        set_node_input(wf, "42", "value", 42)
        self.assertEqual(wf["42"]["inputs"]["value"], 42)

    def test_missing_node(self) -> None:
        wf: dict = {}
        with self.assertRaises(ComfyWorkflowError):
            set_node_input(wf, "999", "value", 1)

    def test_missing_inputs_creates_dict(self) -> None:
        wf = {"42": {}}
        set_node_input(wf, "42", "value", 1)
        self.assertEqual(wf["42"]["inputs"]["value"], 1)

    def test_workflow_name_in_error(self) -> None:
        wf: dict = {}
        with self.assertRaises(ComfyWorkflowError) as ctx:
            set_node_input(wf, "999", "value", 1, workflow_name="test.json")
        self.assertIn("test.json", str(ctx.exception))
