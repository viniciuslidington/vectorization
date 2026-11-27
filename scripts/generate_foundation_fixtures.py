"""Generate public, synthetic SPEC-00 fixtures and the packaged schema."""

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel
from pydantic.json_schema import models_json_schema

from logo_vectorization.core import (
    ArtifactRef,
    BackgroundPolicy,
    BBox,
    Bounds,
    ComponentKind,
    Config,
    ContentType,
    DetectionResult,
    DetectionStatus,
    Document,
    ErrorCode,
    EvaluationReference,
    EvaluationSettings,
    Frame,
    InstanceOutcome,
    InstanceStatus,
    IsolatedLogo,
    Issue,
    LogoInstance,
    Manifest,
    Metric,
    Page,
    ProcessingStatus,
    Producer,
    QualityReport,
    QualityStatus,
    ReferenceKind,
    RunResult,
    RunSummary,
    Scope,
    SourceFormat,
    SourceInput,
    SourceSelector,
    Stage,
    StageError,
    Strategy,
    Support,
    Transform,
    VectorAsset,
    VisualComponent,
    asset_id,
    canonical_json,
    component_id,
    digest_bytes,
    document_id,
    instance_id,
    page_id,
    pdf_to_page,
    resolve_config,
)
from logo_vectorization.core.interfaces import (
    DocumentParser,
    LogoDetector,
    QualityEvaluator,
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/foundation"
SCHEMA = ROOT / "src/logo_vectorization/schemas/v1/contracts.json"
PRODUCER = Producer(name="synthetic_fixture", version="1")
SOURCE = b"M00 synthetic source label; not a PDF fixture\n"
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 10"><path d="M0 0H20V10H0Z"/></svg>\n'


@dataclass(frozen=True)
class FixtureParser:
    document: Document

    def parse_document(self, source: SourceInput, config: Config) -> Document:
        if source.artifact != self.document.source_ref:
            raise StageError(
                Issue.create(ErrorCode.INVALID_INPUT, Scope.DOCUMENT, Stage.INGESTION)
            )
        return self.document


@dataclass(frozen=True)
class FixtureDetector:
    responses: tuple[DetectionResult, ...]

    def detect_logos(self, page: Page, config: Config) -> DetectionResult:
        return self.responses[page.index]


class FixtureEvaluator:
    def evaluate(
        self, asset: VectorAsset, reference: EvaluationReference, config: Config
    ) -> QualityReport:
        return QualityReport(
            asset_id=asset.id,
            evaluator=PRODUCER,
            reference_kind=reference.kind,
            settings=reference.settings,
            metrics=(
                Metric(name="fixture_metric", value=1, unit="ratio", required=True),
            ),
            status=QualityStatus.PASSED,
        )


def fixture_manifests() -> dict[str, Manifest]:
    config = resolve_config()
    source = ArtifactRef(
        key="fixture/source.dat",
        content_type="application/pdf",
        sha256=digest_bytes(SOURCE),
        size_bytes=len(SOURCE),
    )
    svg = ArtifactRef(
        key="fixture/logo.svg",
        content_type="image/svg+xml",
        sha256=digest_bytes(SVG),
        size_bytes=len(SVG),
    )
    doc_id = document_id(source.sha256)
    crop = Bounds((10, 20, 210, 120))

    def component(index: int) -> VisualComponent:
        identifier = page_id(doc_id, index)
        return VisualComponent(
            id=component_id(identifier, 0),
            page_id=identifier,
            bbox=BBox((0, 0, 0.1, 0.1)),
            native_bbox=Bounds((10, 110, 30, 120)),
            native_frame=Frame.PDF_USER,
            kind=ComponentKind.PATH,
            source_ref=SourceSelector(
                artifact=source, page_index=index, adapter=PRODUCER, object_key="path:0"
            ),
            paint_order=0,
            support=Support.SUPPORTED,
        )

    def manifest(*statuses: DetectionStatus) -> Manifest:
        pages = tuple(
            Page(
                id=page_id(doc_id, index),
                index=index,
                width=200,
                height=100,
                native_units="pdf_user_unit",
                native_bounds=crop,
                content_type={
                    DetectionStatus.EMPTY: ContentType.EMPTY,
                    DetectionStatus.UNSUPPORTED: ContentType.UNSUPPORTED,
                }.get(status, ContentType.VECTOR),
                native_to_page=pdf_to_page(crop, 0),
                components=(component(index),)
                if status == DetectionStatus.DETECTED
                else (),
            )
            for index, status in enumerate(statuses)
        )
        parser: DocumentParser = FixtureParser(
            Document(
                id=doc_id,
                sha256=source.sha256,
                source_format=SourceFormat.PDF,
                source_ref=source,
                pages=pages,
            )
        )
        document = parser.parse_document(SourceInput(artifact=source), config)
        detections: list[DetectionResult] = []
        outcomes: list[InstanceOutcome] = []
        artifacts: list[ArtifactRef] = []
        for page, status in zip(document.pages, statuses, strict=True):
            if status == DetectionStatus.DETECTED:
                logo = LogoInstance(
                    id=instance_id(page.id, 0),
                    page_id=page.id,
                    bbox=BBox((0, 0, 0.1, 0.1)),
                    component_ids=(page.components[0].id,),
                    method=PRODUCER,
                    status=InstanceStatus.DETECTED,
                )
                candidate = VectorAsset(
                    id=asset_id(logo.id, Strategy.NATIVE_EXTRACTION, svg.sha256),
                    logo_id=logo.id,
                    strategy=Strategy.NATIVE_EXTRACTION,
                    svg=svg,
                    view_box=Bounds((0, 0, 20, 10)),
                    producer=PRODUCER,
                    source_component_ids=logo.component_ids,
                )
                reference = EvaluationReference(
                    logo_id=logo.id,
                    bbox=logo.bbox,
                    kind=ReferenceKind.PROXY,
                    background=BackgroundPolicy.PRESERVE,
                    source_ref=page.components[0].source_ref,
                    local_to_page=Transform(
                        source=Frame.SVG_LOCAL,
                        target=Frame.PAGE_NORMALIZED,
                        coefficients=(0.005, 0, 0, 0.01, 0, 0),
                    ),
                    settings=EvaluationSettings(renderer=PRODUCER, width=20, height=10),
                )
                evaluator: QualityEvaluator = FixtureEvaluator()
                report = evaluator.evaluate(candidate, reference, config)
                detections.append(
                    DetectionResult(page_id=page.id, status=status, instances=(logo,))
                )
                outcomes.append(
                    InstanceOutcome(
                        logo_id=logo.id,
                        status=ProcessingStatus.APPROVED,
                        asset=candidate,
                        report=report,
                    )
                )
                artifacts.append(svg)
            else:
                error = {
                    DetectionStatus.NEEDS_REVIEW: ErrorCode.DETECTION_AMBIGUOUS,
                    DetectionStatus.FAILED: ErrorCode.INTERNAL_ERROR,
                    DetectionStatus.UNSUPPORTED: ErrorCode.UNSUPPORTED_FEATURE,
                }.get(status)
                issues = (
                    ()
                    if error is None
                    else (Issue.create(error, Scope.PAGE, Stage.DETECTION, page.id),)
                )
                detections.append(
                    DetectionResult(page_id=page.id, status=status, issues=issues)
                )
        detector: LogoDetector = FixtureDetector(tuple(detections))
        results = tuple(detector.detect_logos(page, config) for page in document.pages)
        return Manifest(
            schema_version=1,
            document=document,
            detections=results,
            outcomes=tuple(outcomes),
            summary=RunSummary.from_outcomes(results, tuple(outcomes)),
            config_digest=config.digest,
            artifacts=tuple(dict.fromkeys(artifacts)),
        )

    return {
        "empty": manifest(DetectionStatus.EMPTY),
        "successful": manifest(DetectionStatus.DETECTED),
        "review": manifest(DetectionStatus.NEEDS_REVIEW),
        "partial": manifest(DetectionStatus.DETECTED, DetectionStatus.FAILED),
        "unsupported": manifest(DetectionStatus.UNSUPPORTED),
    }


def generated_files() -> dict[Path, bytes]:
    wire_models = (
        ArtifactRef,
        Config,
        DetectionResult,
        Document,
        EvaluationReference,
        InstanceOutcome,
        IsolatedLogo,
        Issue,
        LogoInstance,
        Manifest,
        Page,
        QualityReport,
        RunResult,
        SourceInput,
        VectorAsset,
    )
    _, schema = models_json_schema(
        [(model, "validation") for model in wire_models],
        title="Logo Vectorization contracts v1",
    )
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["$ref"] = "#/$defs/Manifest"
    files = {
        SCHEMA: (json.dumps(schema, indent=2, sort_keys=True) + "\n").encode(),
        FIXTURES / "source.dat": SOURCE,
        FIXTURES / "logo.svg": SVG,
    }
    examples: dict[str, BaseModel] = {**fixture_manifests(), "config": resolve_config()}
    for name, example in examples.items():
        files[FIXTURES / f"{name}.json"] = canonical_json(example) + b"\n"
    return files


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="verify files without writing"
    )
    args = parser.parse_args()
    stale = []
    for path, contents in generated_files().items():
        if args.check:
            if not path.is_file() or path.read_bytes() != contents:
                stale.append(str(path.relative_to(ROOT)))
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contents)
    if stale:
        raise SystemExit("Regenerate mismatched files: " + ", ".join(stale))


if __name__ == "__main__":
    main()
