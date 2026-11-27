"""Fit a fixed M05 paint graph to its degraded source using DiffVG on CPU."""

import argparse
import json
import resource
import sys
from dataclasses import asdict, dataclass
from io import BytesIO
from math import isfinite
from pathlib import Path
from time import monotonic
from xml.etree import ElementTree as ET

import numpy as np
from PIL import Image

from logo_vectorization.core import Bounds
from logo_vectorization.evaluation._svg import inspect_svg
from logo_vectorization.geometry._canvas import parse_svg, render, same_raster_topology
from logo_vectorization.geometry._contours import parse_rings, path_data, same_topology

PRODUCER = "m09-diffvg-fixed-contours"
IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


@dataclass(frozen=True)
class Settings:
    iterations: int = 20
    max_displacement_px: float = 0.45
    max_color_delta: float = 0.035
    offset_lr: float = 0.045
    color_lr: float = 0.006
    displacement_penalty: float = 0.015
    roughness_penalty: float = 0.03
    max_paths: int = 1024
    max_points: int = 6500
    max_seconds: float = 35.0
    samples_per_axis: int = 2
    seed: int = 71


SETTINGS = Settings()


def read_scene(raw: bytes, size: tuple[int, int]) -> tuple[ET.Element, list]:
    if len(raw) > 256_000 or max(size) > 128:
        raise ValueError("experiment size budget")
    _, complexity = inspect_svg(
        raw, max_nodes=SETTINGS.max_paths + 2, max_segments=SETTINGS.max_points
    )
    if complexity.segments > SETTINGS.max_points:
        raise ValueError("experiment contour budget")
    view_box = Bounds((0, 0, *size))
    root = parse_svg(raw, view_box, IDENTITY)
    paints = [(path, parse_rings(path.attrib["d"])) for path in root[0]]
    if not paints:
        raise ValueError("empty paint graph")
    return root, paints


def target_pixels(image: Image.Image) -> np.ndarray:
    pixels = np.asarray(image.convert("RGBA"), dtype=np.float32) / 255
    pixels[..., :3] *= pixels[..., 3:4]
    return pixels


def source_loss(source: Image.Image, candidate: Image.Image) -> float:
    return float(np.mean(np.abs(target_pixels(source) - target_pixels(candidate))))


def foreground(image: Image.Image, opaque: bool) -> Image.Image:
    data = np.asarray(image.convert("RGBA"), dtype=np.int16)
    if opaque:
        # The M07 opaque input variants all use white paper. Measure a visible
        # ink partition instead of the fully opaque alpha plane.
        visible = (data[..., 3] >= 128) & (np.max(255 - data[..., :3], axis=-1) >= 32)
    else:
        visible = data[..., 3] >= 128
    return Image.fromarray(visible.astype(np.uint8) * 255)


def fit(baseline: bytes, source: Image.Image, mode: str) -> tuple[bytes | None, dict]:
    import pydiffvg  # type: ignore[import-not-found]
    import torch

    pydiffvg.set_use_gpu(False)
    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)

    settings = SETTINGS
    deadline = monotonic() + settings.max_seconds
    root, paints = read_scene(baseline, source.size)
    size = source.size
    before = render(root, size)
    before_loss = source_loss(source, before)
    baseline_vector_topology_valid = all(
        same_topology(rings, rings) for _, rings in paints
    )
    target = torch.from_numpy(target_pixels(source))
    opaque = source.getchannel("A").getextrema() == (255, 255)
    points = []
    indices = []
    colors = []
    translations = []
    shape_sets = []
    for path, rings in paints:
        offset = tuple(
            map(
                float,
                path.attrib["transform"]
                .removeprefix("translate(")
                .removesuffix(")")
                .split(),
            )
        )
        translations.append(offset)
        layer = []
        for ring in rings:
            layer.append(len(points))
            points.append(torch.tensor(ring, dtype=torch.float32))
        indices.append(layer)
        shape_sets.append(torch.tensor(layer, dtype=torch.int32))
        fill = path.attrib["fill"][1:]
        rgb = [int(fill[index : index + 2], 16) / 255 for index in (0, 2, 4)]
        colors.append((*rgb, float(path.get("fill-opacity", "1"))))

    colors = torch.tensor(colors, dtype=torch.float32)
    active_color = mode == "geometry-and-color"
    offsets = [torch.zeros_like(item, requires_grad=True) for item in points]
    color_offsets = torch.zeros_like(colors[:, :3], requires_grad=active_color)
    optimizer = torch.optim.Adam(
        [
            {"params": offsets, "lr": settings.offset_lr},
            *(
                [{"params": [color_offsets], "lr": settings.color_lr}]
                if active_color
                else []
            ),
        ]
    )
    history = []
    best_objective = float("inf")
    best = None
    for _ in range(settings.iterations):
        if monotonic() >= deadline:
            return None, {
                "status": "time_budget",
                "independent_source_loss_before": before_loss,
                "iterations": len(history),
            }
        optimizer.zero_grad(set_to_none=True)
        shapes = []
        groups = []
        for layer, paint_offset in enumerate(translations):
            translation = torch.tensor(paint_offset, dtype=torch.float32)
            for index in indices[layer]:
                shapes.append(
                    pydiffvg.Polygon(points[index] + offsets[index] + translation, True)
                )
            color = torch.cat(
                (
                    (colors[layer, :3] + color_offsets[layer]).clamp(0, 1),
                    colors[layer, 3:],
                )
            )
            groups.append(
                pydiffvg.ShapeGroup(shape_sets[layer], color, use_even_odd_rule=True)
            )
        scene = pydiffvg.RenderFunction.serialize_scene(*size, shapes, groups)
        generated = pydiffvg.RenderFunction.apply(
            *size,
            settings.samples_per_axis,
            settings.samples_per_axis,
            settings.seed,
            None,
            *scene,
        )
        generated = torch.cat(
            (generated[..., :3] * generated[..., 3:4], generated[..., 3:4]), dim=-1
        )
        error = (generated - target).abs().mean()
        deviations = torch.stack([offset.square().mean() for offset in offsets]).mean()
        roughness = torch.stack(
            [(offset - offset.roll(1, dims=0)).square().mean() for offset in offsets]
        ).mean()
        objective = (
            error
            + settings.displacement_penalty * deviations
            + settings.roughness_penalty * roughness
        )
        if not torch.isfinite(objective):
            return None, {"status": "non_finite_objective"}
        history.append(float(error.detach()))
        objective_value = float(objective.detach())
        if objective_value < best_objective:
            best_objective = objective_value
            best = (
                len(history) - 1,
                [item.detach().clone() for item in offsets],
                color_offsets.detach().clone(),
            )
        if len(history) == settings.iterations:
            break
        objective.backward()
        optimizer.step()
        with torch.no_grad():
            for offset in offsets:
                offset.clamp_(
                    -settings.max_displacement_px, settings.max_displacement_px
                )
            color_offsets.clamp_(-settings.max_color_delta, settings.max_color_delta)
        del scene, generated, objective

    assert best is not None
    best_iteration, offsets, color_offsets = best
    info = {
        "status": "fit",
        "optimizer_selected_iteration": best_iteration,
        "iterations": len(history),
        "optimizer_source_loss_first": history[0],
        "optimizer_source_loss_last": history[-1],
        "optimizer_source_loss_selected": history[best_iteration],
        "baseline_vector_topology_valid": baseline_vector_topology_valid,
        "independent_source_loss_before": before_loss,
    }
    if best_iteration == 0:
        return None, {**info, "status": "baseline_objective_best"}
    if not baseline_vector_topology_valid:
        return None, {**info, "status": "baseline_vector_topology_guard"}
    for layer, (path, original) in enumerate(paints):
        fitted = tuple(
            tuple(
                tuple(round(float(value), 3) for value in point)
                for point in (points[index] + offsets[index]).detach().tolist()
            )
            for index in indices[layer]
        )
        if not same_topology(original, fitted):
            return None, {**info, "status": "vector_topology_guard"}
        path.set("d", path_data(fitted))
        rounded = (
            ((colors[layer, :3] + color_offsets[layer]).detach().clamp(0, 1) * 255)
            .round()
            .to(torch.int32)
        )
        path.set("fill", "#" + "".join(f"{value:02x}" for value in rounded.tolist()))

    raw = ET.tostring(root, encoding="utf-8")
    if len(raw) > min(256_000, len(baseline) * 4):
        return None, {**info, "status": "serialized_size_guard"}
    _, complexity = inspect_svg(
        raw, max_nodes=settings.max_paths + 2, max_segments=settings.max_points
    )
    _, baseline_complexity = inspect_svg(
        baseline, max_nodes=settings.max_paths + 2, max_segments=settings.max_points
    )
    if complexity != baseline_complexity:
        return None, {**info, "status": "complexity_guard"}
    after = render(root, size)
    baseline_root = parse_svg(baseline, Bounds((0, 0, *size)), IDENTITY)
    if not all(
        same_raster_topology(
            foreground(
                render(baseline_root, frame),
                opaque,
            ),
            foreground(render(root, frame), opaque),
            deadline,
        )
        for frame in (size, (2 * size[0], 2 * size[1]))
    ):
        return None, {**info, "status": "raster_topology_guard"}
    after_loss = source_loss(source, after)
    info["independent_source_loss_after"] = after_loss
    if not isfinite(after_loss) or before_loss - after_loss <= 1e-6:
        return raw, {**info, "status": "no_independent_source_gain"}
    return raw, info


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("mode", choices=("geometry", "geometry-and-color"))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with Image.open(
        BytesIO(args.source.read_bytes()), formats=["PNG", "JPEG"]
    ) as image:
        if max(image.size) > 128:
            raise ValueError("experiment input size budget")
        raw, info = fit(args.baseline.read_bytes(), image.convert("RGBA"), args.mode)
    if raw is not None:
        with args.output.open("xb") as destination:
            destination.write(raw)
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    peak = rss / (1024**2 if sys.platform == "darwin" else 1024)
    print(
        json.dumps(
            {"settings": asdict(SETTINGS), "peak_rss_mib": peak, **info},
            sort_keys=True,
            allow_nan=False,
        )
    )


if __name__ == "__main__":
    main()
