"""Application factories and command-line entry point for the editor API."""

from __future__ import annotations

import argparse
import copy
from asyncio import CancelledError, create_task, sleep
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from re import fullmatch
from typing import Any
from urllib.parse import urlsplit

import uvicorn
from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from ..core import Config
from . import inspection
from .application.documents import UploadDocument
from .application.exports import ExportAssets
from .auth import HostedSessions
from .contracts import ErrorEnvelope, JobStart, PrintRequest, SelectionWrite
from .database import CHUNK_BYTES, Database, DbJobs, DbRegistry, DbSessions
from .delivery.routes import build_delivery_router
from .delivery.service import DeliveryService
from .entitlements.models import Limits
from .entitlements.routes import build_entitlements_router
from .entitlements.service import StaticEntitlements
from .http import access, documents, exports, policy
from .http import jobs as job_routes
from .http.editor import mount_editor
from .identity.google import GoogleOidcClient
from .identity.routes import build_identity_router
from .identity.service import IdentityService
from .jobs import Jobs
from .library.routes import build_library_router
from .library.service import LibraryService
from .platform.clock import Clock, SystemClock
from .platform.db import DatabasePool
from .platform.errors import inject_error_documentation
from .platform.http import install_v2_boundary, install_v2_cors
from .platform.ids import IdGenerator, Uuid7Generator
from .platform.observability import ProductMetrics
from .platform.ratelimit import InMemoryRateLimiter, PostgresRateLimiter, RateLimiter
from .printing import SandboxPrintRenderer, V2SandboxPrintRenderer
from .processing.routes import build_processing_router
from .processing.service import ProcessingService
from .runtime import check_worker_sandbox, product_config
from .settings import ProductSettings, load_settings
from .state import Registry
from .storage.models import BlobStore
from .storage.routes import build_dev_storage_router
from .storage.service import build_blob_store


class _ProductAPI(FastAPI):
    def openapi(self) -> dict[str, Any]:
        spec = super().openapi()
        schemas = spec.setdefault("components", {}).setdefault("schemas", {})
        for model in (SelectionWrite, JobStart, PrintRequest):
            if model.__name__ not in schemas:
                schema = model.model_json_schema(
                    ref_template="#/components/schemas/{model}"
                )
                for name, definition in schema.pop("$defs", {}).items():
                    schemas.setdefault(name, definition)
                schemas[model.__name__] = schema
        return inject_error_documentation(spec)


def create_app(
    settings: ProductSettings | None = None,
    *,
    registry: Registry | None = None,
    config: Config | None = None,
    database: Database | None = None,
    editor: Path | None = None,
    public_origin: str | None = None,
    access_key: str | None = None,
    clock: Clock | None = None,
    id_gen: IdGenerator | None = None,
    google_client: GoogleOidcClient | None = None,
    blob_store: BlobStore | None = None,
) -> FastAPI:
    effective_settings = settings or load_settings()
    eff_public_origin = (
        public_origin
        if public_origin is not None
        else (effective_settings.hosted_origin if settings is not None else None)
    )
    eff_access_key = (
        access_key
        if access_key is not None
        else (effective_settings.access_key if settings is not None else None)
    )

    hosts = ["127.0.0.1", "localhost", "testserver"]
    issuer_host = urlsplit(effective_settings.auth.issuer).hostname
    if issuer_host and issuer_host not in hosts:
        hosts.append(issuer_host)
    if effective_settings.auth.mode == "accounts" or effective_settings.env in {
        "preview",
        "staging",
        "prod",
    }:
        hosts = ["*"]

    sessions = None
    if eff_public_origin is not None or eff_access_key is not None:
        if eff_access_key is not None or public_origin is not None:
            origin = urlsplit(eff_public_origin or "")
            if (
                origin.scheme != "https"
                or origin.hostname is None
                or fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", origin.hostname)
                is None
                or origin.port in {0, 443}
                or eff_public_origin
                != f"https://{origin.hostname}"
                + (f":{origin.port}" if origin.port else "")
            ):
                raise ValueError(
                    "VECTORIZATION_PUBLIC_ORIGIN must be a canonical HTTPS origin."
                )
            if (
                eff_access_key is None
                or fullmatch(r"[0-9a-f]{64}", eff_access_key) is None
            ):
                raise ValueError(
                    "Set VECTORIZATION_ACCESS_KEY with a key generated by openssl rand -hex 32."
                )
            hosts = [origin.hostname]
            sessions = (
                DbSessions(eff_access_key, database)
                if database
                else HostedSessions(eff_access_key)
            )
    if editor is not None and (
        not (editor / "index.html").is_file()
        or not (editor / "_next" / "static").is_dir()
    ):
        raise ValueError("--editor requires a built frontend export")

    effective_db = database
    if (
        effective_db is None
        and settings is not None
        and effective_settings.database_url
    ):
        effective_db = Database(
            effective_settings.database_url,
            min_size=effective_settings.db_pool_min,
            max_size=effective_settings.db_pool_max,
        )

    db_pool: DatabasePool | None = None
    db_url = (
        effective_db.url
        if effective_db is not None
        else effective_settings.database_url
    )
    if db_url:
        db_pool = DatabasePool(
            db_url,
            min_size=effective_settings.db_pool_min,
            max_size=effective_settings.db_pool_max,
        )

    effective = config or product_config()
    state: Registry | DbRegistry
    jobs: Jobs | DbJobs
    if effective_db:
        state = DbRegistry(effective_db)
        jobs = DbJobs(state, effective)
    else:
        state = registry or Registry()
        jobs = Jobs(state, effective)

    effective_clock = clock or SystemClock()
    effective_ids = id_gen or Uuid7Generator(effective_clock)
    effective_blob_store = blob_store or build_blob_store(
        effective_settings.storage,
        clock=effective_clock,
        signing_secret=effective_settings.auth.token_pepper,
    )
    rate_limiter: RateLimiter
    if db_pool is not None:
        rate_limiter = PostgresRateLimiter(db_pool, effective_clock)
    else:
        rate_limiter = InMemoryRateLimiter(effective_clock)

    entitlements_service = (
        StaticEntitlements(
            db=db_pool,
            rate_limiter=rate_limiter,
            clock=effective_clock,
            id_gen=effective_ids,
            free_limits=Limits(
                max_file_bytes=effective_settings.limits.max_input_bytes,
                max_pages=effective_settings.limits.max_pages,
            ),
        )
        if db_pool is not None
        else None
    )
    library_service = (
        LibraryService(
            db=db_pool,
            blob_store=effective_blob_store,
            entitlements=entitlements_service,
            settings=effective_settings,
            clock=effective_clock,
            id_gen=effective_ids,
        )
        if db_pool is not None and entitlements_service is not None
        else None
    )

    metrics = ProductMetrics()
    processing_service = (
        ProcessingService(
            db=db_pool,
            library=library_service,
            entitlements=entitlements_service,
            metrics=metrics,
            clock=effective_clock,
            id_gen=effective_ids,
        )
        if db_pool is not None
        and library_service is not None
        and entitlements_service is not None
        else None
    )
    delivery_service = (
        DeliveryService(
            db=db_pool,
            blob_store=effective_blob_store,
            library=library_service,
            processing=processing_service,
            entitlements=entitlements_service,
            renderer=V2SandboxPrintRenderer(effective),
            metrics=metrics,
            clock=effective_clock,
            id_gen=effective_ids,
        )
        if db_pool is not None
        and library_service is not None
        and processing_service is not None
        and entitlements_service is not None
        else None
    )

    identity_service = (
        IdentityService(
            db=db_pool,
            settings=effective_settings,
            rate_limiter=rate_limiter,
            clock=effective_clock,
            id_gen=effective_ids,
            google_client=google_client,
            library_export_collector=(
                library_service.collect_user_export
                if library_service is not None
                else None
            ),
        )
        if db_pool is not None
        else None
    )

    async def janitor() -> None:
        while True:
            await sleep(min(state.ttl_seconds, 30))
            await run_in_threadpool(state.purge_expired)
            if isinstance(jobs, Jobs):
                jobs.purge()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if sessions is not None or effective_settings.env == "prod":
            await run_in_threadpool(check_worker_sandbox)
        if effective_db:
            await run_in_threadpool(effective_db.require_schema)
        elif db_pool is not None:
            await run_in_threadpool(db_pool.require_schema)
        task = create_task(janitor())
        try:
            yield
        finally:
            task.cancel()
            with suppress(CancelledError):
                await task
            if isinstance(jobs, Jobs):
                await run_in_threadpool(jobs.close)
            if effective_db is not None:
                await run_in_threadpool(effective_db.close)
            if db_pool is not None:
                await run_in_threadpool(db_pool.close)
            close_store = getattr(effective_blob_store, "close", None)
            if callable(close_store):
                await run_in_threadpool(close_store)

    app = _ProductAPI(
        title="Logo Vectorization API",
        version="2.0.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        responses={
            401: {"model": ErrorEnvelope},
            404: {"model": ErrorEnvelope},
            422: {"model": ErrorEnvelope},
        },
    )
    app.state.settings = effective_settings
    app.state.db_pool = db_pool
    app.state.identity_service = identity_service
    app.state.blob_store = effective_blob_store
    app.state.entitlements = entitlements_service
    app.state.library_service = library_service
    app.state.metrics = metrics
    app.state.processing_service = processing_service
    app.state.delivery_service = delivery_service

    policy.install(
        app,
        hosts=hosts,
        public_origin=eff_public_origin,
        sessions=sessions,
        editor=editor,
    )
    install_v2_boundary(
        app,
        allow_origins=effective_settings.app_origins,
        preview_origin_regex=effective_settings.effective_preview_origin_regex,
    )
    install_v2_cors(
        app,
        allow_origins=effective_settings.app_origins,
        preview_origin_regex=effective_settings.effective_preview_origin_regex,
    )

    workspace_key = access.WorkspaceAuth(state)
    purge_jobs = jobs.purge if isinstance(jobs, Jobs) else None
    upload = UploadDocument(
        state, lambda data: inspection.inspect_document(data, effective)
    )
    app.include_router(
        access.build_router(sessions, state, workspace_key, after_revoke=purge_jobs)
    )
    app.include_router(
        documents.build_router(
            state,
            upload,
            workspace_key,
            max_input_bytes=effective.limits.max_input_bytes,
            chunk_bytes=CHUNK_BYTES,
            chunks=state if isinstance(state, DbRegistry) else None,
            after_delete=purge_jobs,
        )
    )
    app.include_router(
        job_routes.build_router(
            jobs,
            workspace_key,
            advance=jobs.advance if isinstance(jobs, DbJobs) else None,
        )
    )
    app.include_router(
        exports.build_router(
            jobs, ExportAssets(jobs, SandboxPrintRenderer(effective)), workspace_key
        )
    )
    if identity_service is not None:
        app.include_router(build_identity_router(identity_service))
    if entitlements_service is not None:
        app.include_router(build_entitlements_router(entitlements_service))
    if library_service is not None:
        app.include_router(build_library_router(library_service))
    if processing_service is not None:
        app.include_router(build_processing_router(processing_service))
    if delivery_service is not None:
        app.include_router(build_delivery_router(delivery_service))
    if effective_settings.env in {
        "dev",
        "test",
    } and effective_settings.storage.backend in {"memory", "fs"}:
        app.include_router(build_dev_storage_router(effective_blob_store))

    if sessions is None:

        @app.get("/healthz", include_in_schema=False)
        async def healthz() -> dict[str, str]:
            return {"status": "ok"}

    @app.get("/readyz", include_in_schema=False)
    def readyz() -> JSONResponse:
        checks: dict[str, str] = {
            "database": "not_configured",
            "migrations": "not_configured",
            "storage": "error",
        }
        ready = True
        if db_pool is not None:
            try:
                db_pool.ping()
                checks["database"] = "ok"
            except Exception:
                checks["database"] = "error"
                ready = False
            if checks["database"] == "ok":
                try:
                    db_pool.require_schema()
                    checks["migrations"] = "ok"
                except Exception:
                    checks["migrations"] = "error"
                    ready = False
        else:
            ready = False

        try:
            effective_blob_store.ping()
            checks["storage"] = "ok"
        except Exception:
            checks["storage"] = "error"
            ready = False

        status_code = 200 if ready else 503
        return JSONResponse(
            {"status": "ready" if ready else "not_ready", "checks": checks},
            status_code=status_code,
        )

    @app.get("/v2/openapi.json", include_in_schema=False)
    def v2_openapi() -> dict[str, Any]:
        spec = copy.deepcopy(app.openapi())
        spec["info"] = {"title": "Vetoriza Product API v2", "version": "2.0.0"}
        spec["paths"] = {
            path: item
            for path, item in spec.get("paths", {}).items()
            if path.startswith("/v2/")
        }
        return spec

    if editor is not None:
        mount_editor(app, editor)
    return app


def create_development_app() -> FastAPI:
    """Start the loopback editor against its development database."""
    settings = load_settings()
    if not settings.database_url:
        raise ValueError("Set DATABASE_URL to the development PostgreSQL database.")
    return create_app(
        settings=settings,
        database=Database(
            settings.database_url,
            min_size=settings.db_pool_min,
            max_size=settings.db_pool_max,
        ),
    )


def create_vercel_app() -> FastAPI:
    settings = load_settings()
    origin = settings.hosted_origin
    if not origin:
        raise ValueError(
            "Set VECTORIZATION_PUBLIC_ORIGIN to the editor's HTTPS origin."
        )
    if not settings.database_url:
        raise ValueError("Set DATABASE_URL to the deployment's PostgreSQL database.")
    return create_app(
        settings=settings,
        public_origin=origin,
        access_key=settings.access_key,
        database=Database(
            settings.database_url,
            min_size=settings.db_pool_min,
            max_size=settings.db_pool_max,
        ),
    )


def create_hosted_app() -> FastAPI:
    settings = load_settings()
    if not settings.public_origin:
        raise ValueError(
            "Set VECTORIZATION_PUBLIC_ORIGIN to the editor's HTTPS origin."
        )
    return create_app(
        settings=settings,
        editor=Path("frontend/out"),
        public_origin=settings.public_origin,
        access_key=settings.access_key,
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--port", type=int, default=8765, choices=range(1, 65536), metavar="PORT"
    )
    parser.add_argument("--ttl-seconds", type=int, default=3600)
    parser.add_argument("--editor", type=Path, metavar="DIRECTORY")
    args = parser.parse_args(argv)
    if args.ttl_seconds < 1:
        parser.error("--ttl-seconds must be positive")
    try:
        app = create_app(
            registry=Registry(ttl_seconds=args.ttl_seconds), editor=args.editor
        )
    except ValueError as error:
        parser.error(str(error))
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=args.port,
        proxy_headers=False,
        access_log=False,
        limit_concurrency=32,
    )
