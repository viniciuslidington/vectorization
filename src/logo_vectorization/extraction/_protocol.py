"""Private wire protocol for the native extraction worker."""

from logo_vectorization.core import Config, ErrorCode, IsolatedLogo
from logo_vectorization.core._wire import WireModel


class Request(WireModel):
    logo: IsolatedLogo
    config: Config


class Response(WireModel):
    code: ErrorCode | None = None
    width: float | None = None
    height: float | None = None
    engine_version: str | None = None


class NativeError(Exception):
    def __init__(self, code: ErrorCode) -> None:
        self.code = code
        super().__init__(code.value)
