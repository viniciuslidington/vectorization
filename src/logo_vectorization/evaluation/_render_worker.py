"""Render prevalidated SVG in a time- and output-bounded local worker."""

import resource
import sys
from xml.etree import ElementTree as ET

from ._svg import render_svg


def main() -> None:
    width, height, max_bytes, rss = map(int, sys.argv[1:])
    size = (width, height)
    if sys.platform.startswith("linux") and rss:
        _, hard = resource.getrlimit(resource.RLIMIT_AS)
        cap = rss if hard == resource.RLIM_INFINITY else min(rss, hard)
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    output = 4 * width * height
    _, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    cap = output if hard == resource.RLIM_INFINITY else min(output, hard)
    resource.setrlimit(resource.RLIMIT_FSIZE, (cap, cap))
    svg = sys.stdin.buffer.read(max_bytes + 1)
    if len(svg) > max_bytes:
        raise SystemExit(1)
    rendered = render_svg(ET.fromstring(svg), size)
    sys.stdout.buffer.write(rendered.tobytes())


if __name__ == "__main__":
    main()
