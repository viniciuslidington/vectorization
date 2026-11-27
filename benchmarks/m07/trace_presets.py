"""Compare the two M05 tracing presets on the frozen M07 reference identities."""

import argparse
import platform
from collections import Counter
from importlib.metadata import version
from pathlib import Path
from typing import Any

from PIL import Image

from logo_vectorization.core import digest_bytes, resolve_config

from .run import EDGE, FAMILIES, PAPER, _draw, _dump, _quality, _render

PRESETS = ("none", "polygon")


def run(output: Path) -> dict[str, Any]:
    output.mkdir(parents=True, exist_ok=False)
    cases = []
    configurations = {
        mode: resolve_config({"options.tracing.mode": mode}) for mode in PRESETS
    }
    for identity in FAMILIES:
        master = _render(_draw(identity))
        mask = master.getchannel("A").point(lambda alpha: 255 if alpha >= 128 else 0)
        opaque = Image.alpha_composite(Image.new("RGBA", master.size, PAPER), master)
        for variant, source, reference in (
            ("alpha", master, master),
            ("low-resolution", _render(_draw(identity), EDGE // 2), master),
            ("jpeg", opaque, opaque),
        ):
            arms = {}
            references = set()
            for mode, config in configurations.items():
                location = output / identity.split / identity.name / variant / mode
                location.mkdir(parents=True)
                case = _quality(
                    location, identity, variant, reference, mask, source, config
                )
                _dump(location / "case.json", case)
                references.add(
                    tuple(
                        digest_bytes((location / filename).read_bytes())
                        for filename in (
                            "input.jpg" if variant == "jpeg" else "input.png",
                            "reference.png",
                            "mask.png",
                        )
                    )
                )
                report = case.get("report")
                arms[mode] = {
                    "status": report["status"] if report else "trace_failed",
                    "trace_ms": case.get("trace_ms"),
                    "trace_issue": case.get("trace_issue"),
                    "svg_sha256": case["asset"]["svg"]["sha256"] if report else None,
                    "metrics": {
                        item["name"]: item["value"] for item in report["metrics"]
                    }
                    if report
                    else {},
                }
            if len(references) != 1:
                raise RuntimeError("Tracing presets were evaluated on different inputs")
            [(input_sha, reference_sha, mask_sha)] = references
            cases.append(
                {
                    "identity": identity.name,
                    "split": identity.split,
                    "variant": variant,
                    "input_sha256": input_sha,
                    "reference_sha256": reference_sha,
                    "mask_sha256": mask_sha,
                    "presets": arms,
                }
            )
    report = {
        "format": 1,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "dependencies": {
            name: version(name) for name in ("vtracer", "resvg-py", "pillow")
        },
        "config_digests": {
            mode: config.digest for mode, config in configurations.items()
        },
        "cases": cases,
        "status_by_preset": {
            mode: dict(Counter(case["presets"][mode]["status"] for case in cases))
            for mode in PRESETS
        },
    }
    _dump(output / "summary.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report = run(args.output)
    print(report["status_by_preset"])
