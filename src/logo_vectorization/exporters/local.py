"""Stage a deterministic manifest and standalone SVGs in a fresh local directory."""

from pathlib import Path
from tempfile import TemporaryDirectory

from .._publication import publish_directory
from ..core import (
    ArtifactRef,
    Config,
    ErrorCode,
    InstanceOutcome,
    Issue,
    Manifest,
    ProcessingStatus,
    RunResult,
    RunSummary,
    Scope,
    Stage,
    StageError,
    canonical_json,
    digest_bytes,
)
from ..evaluation._svg import inspect_svg
from ..ingestion.parser import ArtifactStore


def _problem(code: ErrorCode) -> StageError:
    return StageError(Issue.create(code, Scope.DOCUMENT, Stage.EXPORT))


class LocalManifestExporter:
    def __init__(self, store: ArtifactStore, *, include_review: bool = False) -> None:
        self._store = store
        self._include_review = include_review

    def export(self, results: RunResult, output_dir: Path, config: Config) -> Manifest:
        output_dir = output_dir.absolute()
        if output_dir.exists() or output_dir.is_symlink():
            raise _problem(ErrorCode.INVALID_INPUT)

        try:
            output_dir.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(
                prefix=".logo-export-", dir=output_dir.parent
            ) as temp:
                staging = Path(temp)
                outcomes, artifacts = self._stage(results, staging, config)
                manifest = Manifest(
                    document=results.document,
                    detections=results.detections,
                    outcomes=outcomes,
                    summary=RunSummary.from_outcomes(results.detections, outcomes),
                    issues=results.issues,
                    schema_version=1,
                    config_digest=config.digest,
                    artifacts=artifacts,
                )
                (staging / "manifest.json").write_bytes(
                    canonical_json(manifest) + b"\n"
                )
                publish_directory(staging, output_dir, marker="manifest.json")
                return manifest
        except (FileExistsError, FileNotFoundError, NotADirectoryError):
            raise _problem(ErrorCode.INVALID_INPUT) from None
        except OSError:
            raise _problem(ErrorCode.INTERNAL_ERROR) from None

    def _stage(
        self,
        results: RunResult,
        staging: Path,
        config: Config,
    ) -> tuple[tuple[InstanceOutcome, ...], tuple[ArtifactRef, ...]]:
        outcomes = []
        artifacts = []
        for ordinal, original in enumerate(results.outcomes, 1):
            stem = f"logo_{ordinal:03}"
            outcome = original
            asset = outcome.asset
            approved = outcome.status == ProcessingStatus.APPROVED
            if asset is not None and (approved or self._include_review):
                try:
                    svg = self._verified_svg(asset.svg, config)
                except StageError as error:
                    if approved:
                        outcome = outcome.model_copy(
                            update={
                                "status": ProcessingStatus.FAILED,
                                "issues": (
                                    *outcome.issues,
                                    Issue.create(
                                        error.issue.code,
                                        Scope.ASSET,
                                        Stage.EXPORT,
                                        asset.id,
                                    ),
                                ),
                            }
                        )
                else:
                    key = f"{stem}.svg" if approved else f"review/{stem}.svg"
                    exported = ArtifactRef(
                        key=key,
                        content_type=asset.svg.content_type,
                        sha256=asset.svg.sha256,
                        size_bytes=len(svg),
                    )
                    target = staging / key
                    target.parent.mkdir(exist_ok=True)
                    target.write_bytes(svg)
                    artifacts.append(exported)
                    outcome = outcome.model_copy(
                        update={"asset": asset.model_copy(update={"svg": exported})}
                    )
            outcomes.append(outcome)
            if outcome.report is not None:
                key = f"reports/{stem}.json"
                data = canonical_json(outcome.report) + b"\n"
                target = staging / key
                target.parent.mkdir(exist_ok=True)
                target.write_bytes(data)
                artifacts.append(
                    ArtifactRef(
                        key=key,
                        content_type="application/json",
                        sha256=digest_bytes(data),
                        size_bytes=len(data),
                    )
                )
        return tuple(outcomes), tuple(artifacts)

    def _verified_svg(self, ref: ArtifactRef, config: Config) -> bytes:
        limit = config.limits.max_svg_artifact_bytes
        try:
            svg = self._store.read(ref, max_bytes=limit)
            if len(svg) > limit:
                raise _problem(ErrorCode.LIMIT_EXCEEDED)
            if not ref.verifies(svg):
                raise ValueError("candidate bytes and asset contract differ")
            inspect_svg(svg)
            return svg
        except OSError:
            raise _problem(ErrorCode.INTERNAL_ERROR) from None
        except (
            KeyError,
            ValueError,
            SyntaxError,
            IndexError,
            AssertionError,
            ZeroDivisionError,
            Warning,
        ):
            raise _problem(ErrorCode.INVALID_INPUT) from None
