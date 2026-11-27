"""Private wire protocol for the native extraction worker."""

import re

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


_SHA256 = re.compile(r"[0-9a-f]{64}")


def authorized_font_digests(config: Config) -> frozenset[str]:
    value = next(
        (
            option.value
            for option in config.options
            if option.key == "extraction.authorized_font_sha256"
        ),
        None,
    )
    if value is None:
        return frozenset()
    if not isinstance(value, str):
        raise ValueError("invalid authorized font digests")
    permitted = frozenset(digest.strip() for digest in value.split(","))
    if not permitted or any(not _SHA256.fullmatch(digest) for digest in permitted):
        raise ValueError("invalid authorized font digests")
    return permitted
