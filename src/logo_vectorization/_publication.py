"""Publish staged files into an exclusively reserved local directory."""

from contextlib import suppress
from pathlib import Path


def publish_directory(staging: Path, output: Path, *, marker: str) -> None:
    output.mkdir(mode=0o700)
    files: list[Path] = []
    directories: list[Path] = [output]
    try:
        for entry in sorted(
            staging.rglob("*"),
            key=lambda item: (
                item.relative_to(staging) == Path(marker),
                item.relative_to(staging),
            ),
        ):
            target = output / entry.relative_to(staging)
            if entry.is_dir():
                target.mkdir(mode=0o700)
                directories.append(target)
            else:
                target.hardlink_to(entry)
                files.append(target)
    except OSError:
        for file in reversed(files):
            with suppress(OSError):
                file.unlink()
        for directory in reversed(directories):
            with suppress(OSError):
                directory.rmdir()
        raise
