"""Tests for ComfyClient (with mocked HTTP)."""

from __future__ import annotations

import os
from unittest import TestCase, mock

from comfy.client import ComfyClient, GenerationResult
from comfy.exceptions import ComfyConfigError, ComfyTimeoutError
from comfy.workflow import load_workflow


class TestConfig(TestCase):
    """URL resolution rules."""

    def test_env_var(self) -> None:
        os.environ["COMFY_URL"] = "http://test-host:8188"
        try:
            client = ComfyClient()
            self.assertEqual(client.url, "http://test-host:8188")
        finally:
            del os.environ["COMFY_URL"]

    def test_cli_overrides_env(self) -> None:
        os.environ["COMFY_URL"] = "http://env-host:8188"
        try:
            client = ComfyClient(url="http://cli-host:8188")
            self.assertEqual(client.url, "http://cli-host:8188")
        finally:
            del os.environ["COMFY_URL"]

    def test_env_priority_over_cli(self) -> None:
        """CLI has priority over env — passing None falls back to env."""
        os.environ["COMFY_URL"] = "http://env-host:8188"
        try:
            client = ComfyClient(url=None)
            self.assertEqual(client.url, "http://env-host:8188")
        finally:
            del os.environ["COMFY_URL"]

    def test_neither_sets_url(self) -> None:
        old = os.environ.pop("COMFY_URL", None)
        try:
            with self.assertRaises(ComfyConfigError):
                ComfyClient(url=None)
        finally:
            if old is not None:
                os.environ["COMFY_URL"] = old

    def test_trailing_slash_stripped(self) -> None:
        client = ComfyClient(url="http://host:8188/")
        self.assertEqual(client.url, "http://host:8188")


class TestGenerateMock(TestCase):
    """generate() with mocked HTTP session."""

    def _make_client(self) -> ComfyClient:
        return ComfyClient(url="http://mock:8188")

    def test_generate_completes(self) -> None:
        client = self._make_client()
        workflow = load_workflow("image_qwen_image_2_1_turbo_t2i.json")

        # Mock POST /prompt
        post_resp = mock.MagicMock()
        post_resp.json.return_value = {"prompt_id": "abc-123"}
        post_resp.raise_for_status = mock.MagicMock()
        client._session.post = mock.MagicMock(return_value=post_resp)

        # Mock GET /history — first call returns empty, second returns completed
        history_entry = {
            "status": {"completed": True},
            "outputs": {
                "461": {
                    "images": [
                        {
                            "filename": "test.png",
                            "subfolder": "",
                            "type": "output",
                        }
                    ]
                }
            },
        }
        empty_resp = mock.MagicMock()
        empty_resp.json.return_value = {}
        empty_resp.raise_for_status = mock.MagicMock()

        full_resp = mock.MagicMock()
        full_resp.json.return_value = {"abc-123": history_entry}
        full_resp.raise_for_status = mock.MagicMock()

        dl_resp = mock.MagicMock()
        dl_resp.content = b"\x89PNG\r\n\x1a\nfake"
        dl_resp.raise_for_status = mock.MagicMock()

        call_count = [0]

        def request_side_effect(method, url, **kwargs):
            if "/history/" in url:
                call_count[0] += 1
                if call_count[0] <= 1:
                    return empty_resp
                return full_resp
            # /view download
            return dl_resp

        client._session.request = mock.MagicMock(side_effect=request_side_effect)

        result = client.generate(workflow, max_wait=10.0)

        self.assertEqual(result.prompt_id, "abc-123")
        self.assertEqual(result.status, "completed")
        self.assertEqual(len(result.image_refs), 1)
        self.assertEqual(result.image_refs[0].filename, "test.png")

        client.close()

    def test_generate_timeout(self) -> None:
        client = self._make_client()
        workflow = load_workflow("image_qwen_image_2_1_turbo_t2i.json")

        # Mock POST /prompt
        post_resp = mock.MagicMock()
        post_resp.json.return_value = {"prompt_id": "timeout-id"}
        post_resp.raise_for_status = mock.MagicMock()
        client._session.post = mock.MagicMock(return_value=post_resp)

        # History never returns the prompt_id
        mock_resp = mock.MagicMock()
        mock_resp.json.return_value = {}
        mock_resp.raise_for_status = mock.MagicMock()
        client._session.get = mock.MagicMock(return_value=mock_resp)

        with self.assertRaises(ComfyTimeoutError):
            client.generate(workflow, max_wait=0.1)

        client.close()

    def test_execution_error_in_history(self) -> None:
        """Execution error messages in history raise ComfyServerError."""
        client = self._make_client()
        workflow = load_workflow("image_qwen_image_2_1_turbo_t2i.json")

        post_resp = mock.MagicMock()
        post_resp.json.return_value = {"prompt_id": "err-id"}
        post_resp.raise_for_status = mock.MagicMock()
        client._session.post = mock.MagicMock(return_value=post_resp)

        error_entry = {
            "status": {
                "completed": True,
                "messages": [["execution_error", "Something went wrong"]],
            },
            "outputs": {},
        }
        err_resp = mock.MagicMock()
        err_resp.json.return_value = {"err-id": error_entry}
        err_resp.raise_for_status = mock.MagicMock()
        client._session.request = mock.MagicMock(return_value=err_resp)

        from comfy.exceptions import ComfyServerError

        with self.assertRaises(ComfyServerError):
            client.generate(workflow, max_wait=10.0)

        client.close()


class TestContextManager(TestCase):
    """ComfyClient works as a context manager."""

    def test_context_manager(self) -> None:
        with ComfyClient(url="http://test:8188") as client:
            self.assertIsInstance(client, ComfyClient)
