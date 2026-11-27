"""Validate CLI adapter options before opening a document."""

from ..core import Config, ErrorCode, Issue, Scope, Stage, StageError
from ..detection._geometry import Options as DetectionOptions
from ..extraction._protocol import authorized_font_digests
from ..geometry.refiner import _Settings as GeometrySettings
from ..isolation.isolator import _Options as IsolationOptions
from ..tracing._protocol import Settings as TraceSettings


def validate_options(config: Config, *, inspect: bool) -> None:
    try:
        DetectionOptions.from_config(config)
        if not inspect:
            IsolationOptions.from_config(config)
            TraceSettings.from_config(config)
            GeometrySettings.from_config(config)
            authorized_font_digests(config)
    except ValueError:
        raise StageError(
            Issue.create(ErrorCode.INVALID_INPUT, Scope.DOCUMENT, Stage.PIPELINE)
        ) from None
