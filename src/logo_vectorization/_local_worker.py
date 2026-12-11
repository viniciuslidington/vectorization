"""Launch local adapters with no private paths or credentials in their environment."""

import ctypes
import json
import runpy
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import IO, Any


class WorkerCancelledError(BaseException):
    """Raised inside a worker execution scope when a job cancellation is requested."""


class CancellationHandle:
    """Thread-safe cancellation handle that terminates active sandboxed subprocesses."""

    def __init__(self, *, kill_grace_seconds: float = 2.0) -> None:
        self._kill_grace_seconds = max(0.05, kill_grace_seconds)
        self._cancelled = threading.Event()
        self._lock = threading.Lock()
        self._active_proc: subprocess.Popen[bytes] | None = None
        self._active_done: threading.Event | None = None

    def is_cancelled(self) -> bool:
        return self._cancelled.is_set()

    def check_cancelled(self) -> None:
        if self._cancelled.is_set():
            raise WorkerCancelledError("Processing job cancelled.")

    def cancel(self) -> None:
        """Mark cancelled and terminate any active subprocess (SIGTERM, then SIGKILL)."""
        self._cancelled.set()
        with self._lock:
            proc = self._active_proc
            done = self._active_done
        if proc is None or proc.poll() is not None:
            return
        try:
            proc.terminate()
        except OSError:
            return
        if done is not None:
            done.wait(timeout=self._kill_grace_seconds)
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass

    def run_process(
        self,
        cmd: Sequence[str],
        *,
        input: bytes | None = None,
        stdout: int | IO[Any] | None = None,
        stderr: int | IO[Any] | None = subprocess.DEVNULL,
        cwd: str | Path | None = None,
        env: Mapping[str, str] | None = None,
        timeout: float | None = None,
    ) -> subprocess.CompletedProcess[bytes]:
        """Run `cmd` via Popen while registering it for cooperative SIGTERM/SIGKILL."""
        done = threading.Event()
        with self._lock:
            if self._cancelled.is_set():
                raise WorkerCancelledError("Processing job cancelled before spawn.")
            proc = subprocess.Popen(
                list(cmd),
                stdin=subprocess.PIPE if input is not None else None,
                stdout=stdout,
                stderr=stderr,
                cwd=cwd,
                env=dict(env) if env is not None else None,
            )
            self._active_proc = proc
            self._active_done = done
        try:
            stdout_data, stderr_data = proc.communicate(input=input, timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            if self._cancelled.is_set():
                raise WorkerCancelledError("Processing job cancelled.") from None
            raise
        finally:
            done.set()
            with self._lock:
                if self._active_proc is proc:
                    self._active_proc = None
                    self._active_done = None
        if self._cancelled.is_set():
            raise WorkerCancelledError("Processing job cancelled.")
        return subprocess.CompletedProcess(
            cmd, proc.returncode, stdout=stdout_data, stderr=stderr_data
        )


_CURRENT_CANCELLATION: ContextVar[CancellationHandle | None] = ContextVar(
    "logo_vectorization_cancellation_handle",
    default=None,
)


@contextmanager
def cancellation_scope(handle: CancellationHandle | None) -> Iterator[None]:
    """Bind `handle` to the current execution context for subprocess cancellation."""
    token = _CURRENT_CANCELLATION.set(handle)
    try:
        yield
    finally:
        _CURRENT_CANCELLATION.reset(token)


def current_cancellation_handle() -> CancellationHandle | None:
    """Return the active CancellationHandle in this context, if any."""
    return _CURRENT_CANCELLATION.get()


def run_worker_subprocess(
    cmd: Sequence[str],
    *,
    input: bytes | None = None,
    stdout: int | IO[Any] | None = None,
    stderr: int | IO[Any] | None = subprocess.DEVNULL,
    cwd: str | Path | None = None,
    env: Mapping[str, str] | None = None,
    timeout: float | None = None,
    fallback_run: Callable[..., subprocess.CompletedProcess[bytes]] = subprocess.run,
) -> subprocess.CompletedProcess[bytes]:
    """Run a sandboxed worker subprocess with active cancellation tracking if bound."""
    handle = _CURRENT_CANCELLATION.get()
    if handle is None:
        return fallback_run(
            cmd,
            input=input,
            stdout=stdout,
            stderr=stderr,
            cwd=cwd,
            env=env,
            timeout=timeout,
            check=False,
        )
    handle.check_cancelled()
    if fallback_run is not subprocess.run:
        result = fallback_run(
            cmd,
            input=input,
            stdout=stdout,
            stderr=stderr,
            cwd=cwd,
            env=env,
            timeout=timeout,
            check=False,
        )
        handle.check_cancelled()
        return result
    return handle.run_process(
        cmd,
        input=input,
        stdout=stdout,
        stderr=stderr,
        cwd=cwd,
        env=env,
        timeout=timeout,
    )


def worker_command(module: str) -> tuple[str, ...]:
    return sys.executable, "-I", "-m", "logo_vectorization._local_worker", module


def _restrict_darwin() -> None:
    roots = {
        Path(__file__).resolve().parent,
        Path(sys.base_prefix),
        Path(sys.prefix),
        Path("/System"),
        Path("/usr/lib"),
        Path("/Library/Fonts"),
    }
    files = {
        Path("/dev/null"),
        Path("/dev/random"),
        Path("/dev/urandom"),
        *(Path(entry) for entry in sys.path if entry),
    }

    # Import machinery needs to list the directory containing an editable package.
    # Its other children do not need to be readable.
    rules = [
        *(
            f"(subpath {json.dumps(str(root.resolve()), ensure_ascii=False)})"
            for root in sorted(roots)
        ),
        *(
            f"(literal {json.dumps(str(path.resolve()), ensure_ascii=False)})"
            for path in sorted(files)
        ),
    ]
    profile = (
        "(version 1) (allow default) (deny network*) (deny process-exec) "
        "(deny file-write*) (deny file-read-data) "
        f"(allow file-read-data {' '.join(rules)})"
    )
    sandbox = ctypes.CDLL("/usr/lib/libsandbox.1.dylib")
    sandbox.sandbox_init.argtypes = [
        ctypes.c_char_p,
        ctypes.c_uint64,
        ctypes.POINTER(ctypes.c_char_p),
    ]
    sandbox.sandbox_free_error.argtypes = [ctypes.c_char_p]
    sandbox.sandbox_free_error.restype = None
    error = ctypes.c_char_p()
    if sandbox.sandbox_init(profile.encode(), 0, ctypes.byref(error)) != 0:
        if error:
            sandbox.sandbox_free_error(error)
        raise OSError("could not apply macOS worker policy")


def restrict_worker() -> None:
    if sys.platform == "darwin":
        _restrict_darwin()
    elif sys.platform == "linux":
        from ._linux_worker import restrict_linux_worker

        restrict_linux_worker()
    else:
        raise OSError("unsupported worker sandbox platform")


def main() -> None:
    module = sys.argv.pop(1)
    try:
        restrict_worker()
    except OSError:
        raise SystemExit(
            "Could not establish local worker filesystem and network isolation"
        ) from None
    runpy.run_module(module, run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()
