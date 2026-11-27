"""Consumer-owned adapter boundaries; implementations live in later modules."""

from pathlib import Path
from typing import Protocol

from .config import Config
from .models import (
    ArtifactRef,
    Document,
    EvaluationReference,
    IsolatedLogo,
    LogoInstance,
    Page,
    SourceInput,
    VectorAsset,
)
from .outcomes import DetectionResult, Manifest, QualityReport, RunResult


class ArtifactResolver(Protocol):
    def resolve(self, reference: ArtifactRef) -> bytes:
        """Resolve caller-owned content within the configured scope and budget."""
        ...


class DocumentParser(Protocol):
    def parse_document(self, source: SourceInput, config: Config) -> Document: ...


class LogoDetector(Protocol):
    def detect_logos(self, page: Page, config: Config) -> DetectionResult: ...


class LogoIsolator(Protocol):
    def isolate_logo(
        self, page: Page, logo: LogoInstance, config: Config
    ) -> IsolatedLogo: ...


class VectorExtractor(Protocol):
    def extract_vector(self, isolated: IsolatedLogo, config: Config) -> VectorAsset: ...


class RasterTracer(Protocol):
    def trace_raster(self, isolated: IsolatedLogo, config: Config) -> VectorAsset: ...


class AssetRefiner(Protocol):
    def refine(
        self, asset: VectorAsset, reference: EvaluationReference, config: Config
    ) -> VectorAsset: ...


class QualityEvaluator(Protocol):
    def evaluate(
        self, asset: VectorAsset, reference: EvaluationReference, config: Config
    ) -> QualityReport: ...


class ManifestExporter(Protocol):
    def export(
        self, results: RunResult, output_dir: Path, config: Config
    ) -> Manifest: ...
