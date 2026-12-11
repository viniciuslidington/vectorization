from io import BytesIO
from xml.etree import ElementTree as ET

from PIL import Image, ImageChops, ImageStat

from logo_vectorization.evaluation._svg import render_svg
from logo_vectorization.product.processing import _strip_png


def test_stripes_match_full_render_and_keep_alpha_and_density(monkeypatch):
    width, height = 96, 108
    monkeypatch.setattr(_strip_png, "_STRIP_PIXELS", width * 13)
    svg = """
    <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 42 59.4">
      <svg x="4" y="8" width="30" height="36" viewBox="0 0 30 36" overflow="hidden">
        <path fill="#ed2000" fill-opacity=".55" d="M0 0 Q24 2 29 34 L7 16 Z"/>
      </svg>
    </svg>
    """
    target = BytesIO()
    _strip_png.write_striped_png(target, ET.fromstring(svg), (width, height), 600)
    with Image.open(target) as striped:
        full = render_svg(ET.fromstring(svg), (width, height))
        assert striped.size == full.size
        assert striped.mode == "RGBA"
        assert all(abs(density - 600) < 0.02 for density in striped.info["dpi"])
        assert striped.getpixel((0, 0))[3] == 0
        difference = ImageChops.difference(
            striped.getchannel("A"), full.getchannel("A")
        )
        # Rasterizers can sample a curved edge differently near a viewport edge.
        # The same placement and the opaque/transparent interior must survive.
        assert ImageStat.Stat(difference).mean[0] < 0.2
        assert all(
            difference.getpixel(point) == 0 for point in ((30, 26), (42, 39), (53, 52))
        )
