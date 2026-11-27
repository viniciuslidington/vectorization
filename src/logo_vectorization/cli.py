"""Run local inspection or gated SVG export."""

import argparse
import json
import sys
from pathlib import Path

from .core import (
    Config,
    DetectionStatus,
    ErrorCode,
    Issue,
    RunStatus,
    Scope,
    Stage,
    StageError,
    canonical_json,
    resolve_config,
)


def _invalid_config() -> StageError:
    return StageError(
        Issue.create(ErrorCode.INVALID_INPUT, Scope.DOCUMENT, Stage.PIPELINE)
    )


def _config(args: argparse.Namespace) -> Config:
    base = resolve_config()
    if args.config is not None:
        try:
            if not args.config.is_file():
                raise ValueError("config requires a regular file")
            with args.config.open("rb") as stream:
                data = stream.read(65537)
            if len(data) > 65536:
                raise ValueError("config exceeds byte limit")
            base = Config.model_validate_json(data)
        except (OSError, ValueError):
            raise _invalid_config() from None
    if args.command == "inspect":
        return base
    options = {option.key: option.value for option in base.options}
    for name in ("refine", "include_review"):
        value = getattr(args, name)
        key = f"pipeline.{name}"
        if value is not None:
            options[key] = value
        if key in options and type(options[key]) is not bool:
            raise _invalid_config()
    return resolve_config(
        {f"limits.{key}": value for key, value in base.limits},
        {f"options.{key}": value for key, value in options.items()},
    )


def _run(args: argparse.Namespace, config: Config) -> int:
    from .exporters import LocalManifestExporter
    from .ingestion import MemoryArtifactStore
    from .pipeline import baseline_pipeline
    from .pipeline._configuration import validate_options

    validate_options(config, inspect=args.command == "inspect")

    if args.command == "process" and (args.output.exists() or args.output.is_symlink()):
        raise StageError(
            Issue.create(ErrorCode.INVALID_INPUT, Scope.DOCUMENT, Stage.EXPORT)
        )
    if not args.source.is_file():
        raise StageError(
            Issue.create(ErrorCode.INVALID_INPUT, Scope.DOCUMENT, Stage.INGESTION)
        )
    store = MemoryArtifactStore()
    source = store.add_file(args.source, config=config)
    pipeline = baseline_pipeline(store)
    if args.command == "inspect":
        document, detections = pipeline.inspect(source, config)
        print(
            json.dumps(
                {
                    "document": document.model_dump(mode="json"),
                    "detections": [
                        result.model_dump(mode="json") for result in detections
                    ],
                    "config_digest": config.digest,
                },
                sort_keys=True,
                separators=(",", ":"),
            )
        )
        return (
            0
            if all(
                item.status in {DetectionStatus.DETECTED, DetectionStatus.EMPTY}
                for item in detections
            )
            else 3
        )

    options = {option.key: option.value for option in config.options}
    result = pipeline.process(
        source, config, refine=options.get("pipeline.refine") is True
    )
    exporter = LocalManifestExporter(
        store, include_review=options.get("pipeline.include_review") is True
    )
    manifest = exporter.export(result, args.output, config)
    sys.stdout.buffer.write(canonical_json(manifest.summary) + b"\n")
    return 0 if manifest.summary.status in {RunStatus.COMPLETED, RunStatus.EMPTY} else 3


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="logo-vectorize", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("inspect", "process"):
        command = commands.add_parser(name)
        command.add_argument("source", type=Path)
        command.add_argument("--config", type=Path, help="v1 JSON configuration")
        if name == "process":
            command.add_argument(
                "--output", required=True, type=Path, help="new export directory"
            )
            command.add_argument(
                "--refine", action=argparse.BooleanOptionalAction, default=None
            )
            command.add_argument(
                "--include-review", action=argparse.BooleanOptionalAction, default=None
            )
    args = parser.parse_args(argv)
    try:
        return _run(args, _config(args))
    except StageError as error:
        print(error.issue.model_dump_json(), file=sys.stderr)
        if error.issue.code == ErrorCode.INTERNAL_ERROR:
            return 1
        if error.issue.code in {ErrorCode.INVALID_INPUT, ErrorCode.LIMIT_EXCEEDED} or (
            error.issue.stage == Stage.INGESTION
            and error.issue.code == ErrorCode.UNSUPPORTED_FEATURE
        ):
            return 2
        return 3
    except Exception:
        issue = Issue.create(ErrorCode.INTERNAL_ERROR, Scope.DOCUMENT, Stage.PIPELINE)
        print(issue.model_dump_json(), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
