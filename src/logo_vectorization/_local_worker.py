"""Launch isolated local adapters without passing input filenames or credentials."""

from pathlib import Path
from sys import executable, platform


def worker_command(module: str) -> tuple[str, ...]:
    command = (executable, "-I", "-m", module)
    sandbox = Path("/usr/bin/sandbox-exec")
    if platform == "darwin" and sandbox.is_file():
        profile = "(version 1) (allow default) (deny network*) (deny file-write*)"
        return str(sandbox), "-p", profile, *command
    return command
