"""Worker sandbox verification shared by the API and the queue consumer."""

from __future__ import annotations

from subprocess import DEVNULL, SubprocessError, run
from sys import executable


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
