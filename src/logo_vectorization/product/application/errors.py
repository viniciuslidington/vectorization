"""Editor errors translated by the HTTP adapter."""

from ...core import Issue


class ApiError(Exception):
    def __init__(
        self, status: int, code: str, message: str, *, issue: Issue | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.issue = issue


def _unauthorized() -> ApiError:
    return ApiError(401, "UNAUTHORIZED", "Workspace authentication required.")


def _missing() -> ApiError:
    return ApiError(404, "NOT_FOUND", "Resource not found.")


def _invalid_selection() -> ApiError:
    return ApiError(
        422,
        "INVALID_SELECTION",
        "Selection is inconsistent with the original detections.",
    )
