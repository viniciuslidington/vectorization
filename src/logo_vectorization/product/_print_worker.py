"""Render print files and SVG variants inside the local worker sandbox."""

import json
import resource
import sys
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET

_SVG_NAMESPACE = "http://www.w3.org/2000/svg"


def main() -> None:
    input_limit, output_limit, rss, max_nodes, max_segments = map(int, sys.argv[1:])
    if sys.platform.startswith("linux"):
        _, hard = resource.getrlimit(resource.RLIMIT_AS)
        cap = rss if hard == resource.RLIM_INFINITY else min(rss, hard)
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    _, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    cap = output_limit if hard == resource.RLIM_INFINITY else min(output_limit, hard)
    resource.setrlimit(resource.RLIMIT_FSIZE, (cap, cap))

    from ..evaluation._svg import (
        SvgBudgetExceeded,
        SvgGeometryBudgetExceeded,
        inspect_svg,
        render_svg,
    )
    from .contracts import OUTLINE_BUDGET_EXIT, STANDARD_PRINT_PIXELS, PrintRequest

    options, pixels = json.loads(sys.stdin.buffer.readline(1024))
    svg = sys.stdin.buffer.read(input_limit + 1)
    if options in ("white", "black"):
        from ._outline import outline_svg

        try:
            sys.stdout.buffer.write(
                outline_svg(
                    svg,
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
    if len(svg) > input_limit:
        raise ValueError("SVG exceeds the print input limit")
    root, _ = inspect_svg(svg)
    _, _, logo_width, logo_height = map(
        float, root.attrib["viewBox"].replace(",", " ").split()
    )
    scale = min(
        (layout.width_mm - 2 * layout.margin_mm) / logo_width,
        (layout.height_mm - 2 * layout.margin_mm) / logo_height,
    )
    width, height = logo_width * scale, logo_height * scale

    if layout.format == "pdf":
        import typst

        source = (
            f"#set page(width: {layout.width_mm}mm, height: {layout.height_mm}mm, margin: 0pt)\n"
            '#place(center + horizon, image(bytes(sys.inputs.logo), format: "svg", '
            f'width: {width:.12f}mm, height: {height:.12f}mm, fit: "contain"))'
        )
        # Keep Typst's package paths inside the sandbox's trusted, read-only runtime.
        runtime = Path(__file__).resolve().parent
        compiler = typst.Compiler(
            source.encode(),
            root=runtime,
            package_path=runtime,
            package_cache_path=runtime,
            sys_inputs={"logo": svg.decode("utf-8")},
            ignore_system_fonts=True,
        )
        pdf = compiler.compile(pdf_tags=False)
        if not isinstance(pdf, bytes):
            raise ValueError("Expected a PDF document")
        sys.stdout.buffer.write(pdf)
        return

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

    if pixels[0] * pixels[1] > STANDARD_PRINT_PIXELS:
        from ._strip_png import write_striped_png

        write_striped_png(sys.stdout.buffer, page, (pixels[0], pixels[1]), layout.dpi)
        return

    png = BytesIO()
    render_svg(page, (pixels[0], pixels[1])).save(
        png, format="PNG", dpi=(layout.dpi, layout.dpi)
    )
    sys.stdout.buffer.write(png.getbuffer())


if __name__ == "__main__":
    main()
