"""CPU inference for the frozen M09 detection and mask experiment."""

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from time import perf_counter

import numpy as np
from PIL import Image

from logo_vectorization.core import BBox, Bounds, Frame, RasterRef, local_to_page

from .model_artifacts import ARTIFACTS, verify_snapshot

PROMPT = "logo. emblem. graphic symbol."
SCORE = 0.25
LOW_SCORE = 0.15
TEXT_SCORE = 0.20
NMS_IOU = 0.55
MAX_PROMPTS = 24
DINO_RESIZE = {"shortest_edge": 480, "longest_edge": 800}


@dataclass(frozen=True)
class Candidate:
    box: BBox
    score: float
    label: str


def iou(first: BBox, second: BBox) -> float:
    left, top, right, bottom = first.root
    x, y, u, v = second.root
    intersection = max(0.0, min(right, u) - max(left, x)) * max(
        0.0, min(bottom, v) - max(top, y)
    )
    return intersection / (
        (right - left) * (bottom - top) + (u - x) * (v - y) - intersection
    )


def suppress(boxes: tuple[BBox, ...]) -> tuple[BBox, ...]:
    kept: list[BBox] = []
    for box in boxes:
        if all(iou(box, previous) <= NMS_IOU for previous in kept):
            kept.append(box)
    return tuple(kept)


def pixel_box(bounds: tuple[float, ...], size: tuple[int, int]) -> BBox | None:
    coordinates = tuple(
        min(1.0, max(0.0, value / size[index % 2]))
        for index, value in enumerate(bounds)
    )
    return (
        BBox(coordinates)
        if coordinates[0] < coordinates[2] and coordinates[1] < coordinates[3]
        else None
    )


class LocalModels:
    def __init__(self, weights: Path, threads: int):
        import torch
        from transformers import (  # type: ignore[import-untyped]
            GroundingDinoForObjectDetection,
            GroundingDinoProcessor,
            SamModel,
            SamProcessor,
        )

        torch.set_num_threads(threads)
        torch.set_num_interop_threads(1)
        settings = {"local_files_only": True}
        start = perf_counter()
        for name, item in ARTIFACTS.items():
            verify_snapshot(weights / name, item["files"])
        self.dino_processor = GroundingDinoProcessor.from_pretrained(
            weights / "dino", **settings
        )
        self.dino = GroundingDinoForObjectDetection.from_pretrained(
            weights / "dino",
            use_safetensors=True,
            disable_custom_kernels=True,
            **settings,
        ).eval()
        midpoint = perf_counter()
        self.sam_processor = SamProcessor.from_pretrained(weights / "sam", **settings)
        self.sam = SamModel.from_pretrained(
            weights / "sam", use_safetensors=True, **settings
        ).eval()
        self.startup_ms = {
            "load_and_hash_dino": (midpoint - start) * 1000,
            "load_sam": (perf_counter() - midpoint) * 1000,
        }
        self.torch = torch

    def detect(self, image: Image.Image) -> tuple[Candidate, ...]:
        inputs = self.dino_processor(
            images=image,
            text=PROMPT,
            size=DINO_RESIZE,
            return_tensors="pt",
        )
        with self.torch.inference_mode():
            outputs = self.dino(**inputs)
        [result] = self.dino_processor.post_process_grounded_object_detection(
            outputs,
            input_ids=inputs["input_ids"],
            threshold=LOW_SCORE,
            text_threshold=TEXT_SCORE,
            target_sizes=[image.size[::-1]],
        )
        candidates = []
        for raw, score, label in zip(
            result["boxes"].tolist(),
            result["scores"].tolist(),
            result["text_labels"],
            strict=True,
        ):
            box = pixel_box(tuple(raw), image.size)
            if box is not None:
                candidates.append(Candidate(box, score, label))
        return tuple(sorted(candidates, key=lambda item: (-item.score, item.box.root)))[
            :MAX_PROMPTS
        ]

    def encode_mask_image(self, image: Image.Image):
        inputs = self.sam_processor(images=image, return_tensors="pt")
        with self.torch.inference_mode():
            encoded = self.sam.get_image_embeddings(inputs["pixel_values"])
        return encoded, inputs

    def masks(
        self, embedding, boxes: tuple[BBox, ...], size: tuple[int, int]
    ) -> tuple[np.ndarray, ...]:
        if not boxes:
            return ()
        encoded, inputs = embedding
        ((height, width),) = inputs["reshaped_input_sizes"].tolist()
        prompts = [
            [
                value * (width if index % 2 == 0 else height)
                for index, value in enumerate(box.root)
            ]
            for box in boxes
        ]
        with self.torch.inference_mode():
            outputs = self.sam(
                image_embeddings=encoded,
                input_boxes=self.torch.tensor([prompts], dtype=self.torch.float32),
                multimask_output=True,
            )
            # Apply the model's mask-quality ranking for each prompt.
            best = outputs.iou_scores[0].argmax(dim=1)
            selected = outputs.pred_masks[:, self.torch.arange(len(boxes)), best, None]
            [masks] = self.sam_processor.image_processor.post_process_masks(
                selected, inputs["original_sizes"], inputs["reshaped_input_sizes"]
            )
        if tuple(masks.shape) != (len(boxes), 1, size[1], size[0]):
            raise ValueError("Model mask coordinates disagree with the source canvas")
        return tuple(masks[:, 0].numpy())


def mask_bbox(mask: np.ndarray, fallback: BBox) -> BBox:
    y, x = np.nonzero(mask)
    if not len(x):
        return fallback
    box = pixel_box((x.min(), y.min(), x.max() + 1, y.max() + 1), mask.shape[::-1])
    assert box is not None
    return box


def mask_iou(expected: np.ndarray, predicted: np.ndarray) -> float:
    union = np.count_nonzero(expected | predicted)
    return float(np.count_nonzero(expected & predicted) / union) if union else 0.0


def box_mask(box: BBox, size: tuple[int, int]) -> np.ndarray:
    width, height = size
    left, top, right, bottom = box.root
    xs = (np.arange(width) + 0.5) / width
    ys = (np.arange(height) + 0.5) / height
    return ((top <= ys) & (ys < bottom))[:, None] & ((left <= xs) & (xs < right))


def aligned_mask(
    data: bytes, reference: RasterRef, size: tuple[int, int]
) -> np.ndarray:
    to_page = local_to_page(
        Frame.DISPLAY_PIXELS, Bounds((0, 0, *size)), BBox((0, 0, 1, 1))
    )
    a, b, c, d, e, f = to_page.then(reference.to_page.inverse()).coefficients
    with Image.open(BytesIO(data), formats=["PNG"]) as image:
        if image.size != (reference.width, reference.height):
            raise ValueError(
                "Classical mask dimensions disagree with its raster reference"
            )
        mask = image.convert("L").transform(
            size, Image.Transform.AFFINE, (a, c, e, b, d, f), Image.Resampling.NEAREST
        )
    return np.asarray(mask) >= 128
