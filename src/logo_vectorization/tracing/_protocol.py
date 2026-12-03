"""Private worker types and validated raster tracing settings."""

from typing import Literal

from pydantic import Field

from logo_vectorization.core import Config, ErrorCode, IsolatedLogo
from logo_vectorization.core._wire import WireModel


class Settings(WireModel):
    max_colors: int = Field(default=8, ge=1, le=16)
    color_merge_distance: int = Field(default=18, ge=1, le=80)
    max_pixels: int = Field(default=4_194_304, ge=1, le=25_000_000)
    max_working_bytes: int = Field(default=96 * 1024**2, ge=1)
    mode: Literal["none", "polygon"] = "none"

    @classmethod
    def from_config(cls, config: Config) -> "Settings":
        return cls.model_validate(
            {
                option.key.removeprefix("tracing."): option.value
                for option in config.options
                if option.key.startswith("tracing.")
            }
        )


class Request(WireModel):
    isolated: IsolatedLogo
    config: Config
    settings: Settings
    mask_bytes: int = Field(default=0, ge=0)
    paint: Literal["indexed", "compact", "layered"] = "indexed"


class Response(WireModel):
    code: ErrorCode | None = None
    engine_version: str | None = None
    color_source: str | None = None
    colors: tuple[str, ...] = ()
    alpha_levels: tuple[int, ...] = ()
    paths: int = 0
    commands: int = 0
    palette_review: bool = False
    used_pixel_fallback: bool = False


class TraceError(Exception):
    def __init__(self, code: ErrorCode) -> None:
        self.code = code
        super().__init__(code.value)
