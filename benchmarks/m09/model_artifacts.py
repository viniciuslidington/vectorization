"""Fetch pinned public weights separately from local inference."""

import argparse
import hashlib
import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import Request, urlopen

ARTIFACTS = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))


def verify_file(path: Path, digest: str) -> None:
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ValueError(f"Unexpected digest for {path.parent.name}/{path.name}")


def verify_snapshot(directory: Path, files: dict[str, str]) -> None:
    if {path.name for path in directory.iterdir()} != files.keys():
        raise ValueError(f"Unexpected files in model snapshot {directory.name}")
    for filename, digest in files.items():
        verify_file(directory / filename, digest)


def fetch(destination: Path) -> None:
    def download(name: str) -> None:
        artifact = ARTIFACTS[name]
        folder = destination / name
        folder.mkdir(parents=True, exist_ok=True)
        for filename, digest in artifact["files"].items():
            path = folder / filename
            if path.exists():
                verify_file(path, digest)
                continue
            endpoint = (
                f"https://huggingface.co/{artifact['repository']}/resolve/"
                f"{artifact['revision']}/{filename}?download=true"
            )
            with NamedTemporaryFile(dir=folder, suffix=".part", delete=False) as output:
                staging = Path(output.name)
                try:
                    request = Request(endpoint, headers={"Cache-Control": "no-cache"})
                    with urlopen(request, timeout=120) as response:
                        shutil.copyfileobj(response, output, length=1024 * 1024)
                    output.close()
                    verify_file(staging, digest)
                    staging.replace(path)
                finally:
                    staging.unlink(missing_ok=True)

    with ThreadPoolExecutor(max_workers=len(ARTIFACTS)) as executor:
        for _ in executor.map(download, ARTIFACTS):
            pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    fetch(args.directory)
