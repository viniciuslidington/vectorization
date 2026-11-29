"""The local baseline processing pipeline."""

from functools import partial

from ..ingestion import MemoryArtifactStore
from .engine import Pipeline


def baseline_pipeline(store: MemoryArtifactStore) -> Pipeline:
    # The PDF reference worker imports this package before applying its memory
    # budget. It does not use the numerical evaluator or its native thread pools.
    from ..detection import BaselineDetector
    from ..evaluation import RasterQualityEvaluator
    from ..extraction import NativePdfExtractor
    from ..geometry import PolygonRefiner
    from ..ingestion import IngestionParser
    from ..isolation import BaselineIsolator
    from ..tracing import VTracerRasterTracer
    from ._frame import clip_frame, refine_frame_dark_tones
    from ._reference import make_reference

    tracer = VTracerRasterTracer(store)
    return Pipeline(
        IngestionParser(store),
        BaselineDetector(store),
        BaselineIsolator(store),
        NativePdfExtractor(store),
        tracer,
        partial(make_reference, store),
        RasterQualityEvaluator(store),
        PolygonRefiner(store),
        raster_retry=tracer.trace_raster_with_mask,
        frame_clipper=partial(clip_frame, store),
        dark_tone_refiner=partial(refine_frame_dark_tones, store),
    )


__all__ = ["Pipeline", "baseline_pipeline"]
