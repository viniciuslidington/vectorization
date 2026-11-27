"""Launch local adapters with no private paths or credentials in their environment."""

import ctypes
import json
import runpy
import sys
from pathlib import Path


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
