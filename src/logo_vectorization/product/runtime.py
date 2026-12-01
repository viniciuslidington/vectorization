"""Configuration and worker isolation shared by the API and the queue consumer."""

from subprocess import DEVNULL, SubprocessError, run
from sys import executable

from ..core import Config, resolve_config


def product_config() -> Config:
    return resolve_config({"limits.max_decompressed_bytes_per_document": 32 * 1024**2})


def check_worker_sandbox() -> None:
    try:
        run(
            [
                executable,
                "-I",
                "-c",
                "from logo_vectorization._local_worker import restrict_worker; restrict_worker()",
            ],
            env={},
            stdin=DEVNULL,
            stdout=DEVNULL,
            stderr=DEVNULL,
            timeout=5,
            check=True,
        )
    except (OSError, SubprocessError):
        raise RuntimeError(
            "Could not initialize the document worker sandbox."
        ) from None
