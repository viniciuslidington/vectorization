"""Render print files and SVG variants inside the local worker sandbox."""

import json
import resource
import sys
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET

_SVG_NAMESPACE = "http://www.w3.org/2000/svg"


def _logo_size(
    root: ET.Element, available_width: int, available_height: int
) -> tuple[float, float]:
    _, _, width, height = map(float, root.attrib["viewBox"].replace(",", " ").split())
    scale = min(available_width / width, available_height / height)
    return width * scale, height * scale


def main() -> None:
    input_limit, output_limit, rss, max_nodes, max_segments = map(int, sys.argv[1:])
    if sys.platform.startswith("linux"):
        _, hard = resource.getrlimit(resource.RLIMIT_AS)
        cap = rss if hard == resource.RLIM_INFINITY else min(rss, hard)
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    _, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    cap = output_limit if hard == resource.RLIM_INFINITY else min(output_limit, hard)
    resource.setrlimit(resource.RLIMIT_FSIZE, (cap, cap))

    from ...evaluation._svg import (
        SvgBudgetExceeded,
        SvgGeometryBudgetExceeded,
        inspect_svg,
        render_svg,
    )
    from ._strip_png import STRIP_PIXELS, write_striped_png
    from .printing import OUTLINE_BUDGET_EXIT, PrintRequest

    options, pixels, lengths = json.loads(sys.stdin.buffer.readline(1024))
    if not lengths or any(not 0 < length <= input_limit for length in lengths):
        raise ValueError("SVG exceeds the print input limit")
    svgs = tuple(sys.stdin.buffer.read(length) for length in lengths)
    if not all(len(svg) == length for svg, length in zip(svgs, lengths, strict=True)):
        raise ValueError("Incomplete print input")
    if len(svgs) != 1 and (not isinstance(options, dict) or options["format"] != "pdf"):
        raise ValueError("Multiple SVGs require PDF output")
    if options in ("white", "black"):
        from ._outline import outline_svg

        try:
            sys.stdout.buffer.write(
                outline_svg(
                    svgs[0],
                    options,
                    input_limit,
                    max_nodes=max_nodes,
                    max_segments=max_segments,
                )
            )
        except (SvgBudgetExceeded, SvgGeometryBudgetExceeded):
            raise SystemExit(OUTLINE_BUDGET_EXIT) from None
        return

    layout = PrintRequest.model_validate(options)
    available = (
        layout.width_mm - 2 * layout.margin_mm,
        layout.height_mm - 2 * layout.margin_mm,
    )

    if layout.format == "pdf":
        import typst

        pages = []
        inputs = {}
        for index, svg in enumerate(svgs):
            root, _ = inspect_svg(svg)
            width, height = _logo_size(root, *available)
            key = f"logo{index}"
            inputs[key] = svg.decode("utf-8")
            pages.append(
                f'#place(center + horizon, image(bytes(sys.inputs.{key}), format: "svg", '
                f'width: {width:.12f}mm, height: {height:.12f}mm, fit: "contain"))'
            )
        source = (
            f"#set page(width: {layout.width_mm}mm, height: {layout.height_mm}mm, margin: 0pt)\n"
            + "\n#pagebreak()\n".join(pages)
        )
        # Keep Typst's package paths inside the sandbox's trusted, read-only runtime.
        runtime = Path(__file__).resolve().parent
        compiler = typst.Compiler(
            source.encode(),
            root=runtime,
            package_path=runtime,
            package_cache_path=runtime,
            sys_inputs=inputs,
            ignore_system_fonts=True,
        )
        pdf = compiler.compile(pdf_tags=False)
        if not isinstance(pdf, bytes):
            raise ValueError("Expected a PDF document")
        sys.stdout.buffer.write(pdf)
        return

    root, _ = inspect_svg(svgs[0])
    width, height = _logo_size(root, *available)
    page = ET.Element(
        f"{{{_SVG_NAMESPACE}}}svg",
        {
            "viewBox": f"0 0 {layout.width_mm} {layout.height_mm}",
        },
    )
    root.attrib.update(
        x=str((layout.width_mm - width) / 2),
        y=str((layout.height_mm - height) / 2),
        width=str(width),
        height=str(height),
        overflow="hidden",
        preserveAspectRatio="xMidYMid meet",
    )
    page.append(root)
    if layout.format == "svg":
        ET.register_namespace("", _SVG_NAMESPACE)
        page.set("width", f"{layout.width_mm}mm")
        page.set("height", f"{layout.height_mm}mm")
        sys.stdout.buffer.write(ET.tostring(page, encoding="utf-8"))
        return

    # A single render of a whole A2 page at 300 DPI does not fit the memory cap.
    if pixels[0] * pixels[1] > STRIP_PIXELS:
        write_striped_png(sys.stdout.buffer, page, (pixels[0], pixels[1]), layout.dpi)
        return

    png = BytesIO()
    render_svg(page, (pixels[0], pixels[1])).save(
        png, format="PNG", dpi=(layout.dpi, layout.dpi)
    )
    sys.stdout.buffer.write(png.getbuffer())


if __name__ == "__main__":
    main()
