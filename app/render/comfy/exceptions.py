"""Custom exceptions for the Comfy library."""


class ComfyError(Exception):
    """Base exception for all comfy errors."""


class ComfyConfigError(ComfyError):
    """Raised when configuration is missing or invalid."""


class ComfyWorkflowError(ComfyError):
    """Raised when a workflow JSON is invalid or expected fields are missing."""


class ComfyServerError(ComfyError):
    """Raised when the ComfyUI server returns an error."""


class ComfyTimeoutError(ComfyError):
    """Raised when generation exceeds the timeout."""


class ComfyFileError(ComfyError):
    """Raised on file-related errors (upload/download)."""
