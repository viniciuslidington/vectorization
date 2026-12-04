"""PostgreSQL job queue shared by FastAPI replicas and the Python worker."""

from time import monotonic
from uuid import UUID, uuid4

import psycopg

from ...core import Config
from ..application.errors import ApiError, _missing
from ..contracts import JobStatus, JobView, RegionResult, Selection
from ..job_model import (
    ACTIVE_STATUSES,
    DELIVERABLE_STATUSES,
    MAX_ACTIVE_JOBS,
    MAX_JOBS,
    MAX_JOBS_PER_WORKSPACE,
    JobRecord,
    bundle_bytes,
    enabled_region_count,
    run_region,
    validate_idempotency_key,
)
from .workspaces import DbRegistry, lock_admission, workspace_owner


class DbJobs:
    def __init__(self, registry: DbRegistry, config: Config) -> None:
        self.registry = registry
        self.config = config
        self.database = registry.database

    def _job(
        self,
        db: psycopg.Connection,
        key: str,
        identifier: UUID,
        *,
        with_assets: bool = False,
    ) -> JobRecord:
        row = db.execute(
            """
            SELECT j.document_id,j.selection,j.source_sha256,j.idempotency,j.total,j.status
            FROM vec_job j JOIN vec_document d ON d.id=j.document_id
            JOIN vec_workspace w ON w.token=d.owner
            WHERE j.id=%s AND d.owner=%s AND w.expires > clock_timestamp()
            FOR SHARE OF j
        """,
            (identifier, key),
        ).fetchone()
        if row is None:
            raise _missing()
        job = JobRecord(
            identifier,
            key,
            row[0],
            Selection.model_validate_json(row[1]),
            row[2],
            row[3],
            None,
            row[4],
            JobStatus(row[5]),
        )
        results = db.execute(
            """
            SELECT region_id,result,octet_length(asset),CASE WHEN %s THEN asset END
            FROM vec_result WHERE job_id=%s ORDER BY position
        """,
            (with_assets, identifier),
        )
        for region_id, result, size, asset in results:
            job.regions.append(RegionResult.model_validate_json(result))
            if size is not None:
                job.assets[region_id] = asset if with_assets else b""
                job.output_bytes += size
        return job

    def status(self, key: str, identifier: UUID) -> JobView:
        with self.database.connect() as db:
            return self._job(db, key, identifier).view()

    def start(
        self, key: str, document_id: UUID, revision: int, idempotency: str
    ) -> JobView:
        validate_idempotency_key(idempotency)
        with self.database.connect() as db:
            lock_admission(db)
            document = self.registry.load_document(db, key, document_id, lock=True)
            existing = db.execute(
                "SELECT id FROM vec_job WHERE document_id=%s AND idempotency=%s",
                (document_id, idempotency),
            ).fetchone()
            if existing:
                job = self._job(db, key, existing[0])
                return job.retry(revision)
            counts = db.execute(
                """
                SELECT count(*), count(*) FILTER (WHERE status IN ('queued','running')), count(*) FILTER (WHERE owner=%s)
                FROM vec_job JOIN vec_document ON document_id=vec_document.id
            """,
                (key,),
            ).fetchone()
            assert counts is not None
            if (
                counts[0] >= MAX_JOBS
                or counts[1] >= MAX_ACTIVE_JOBS
                or counts[2] >= MAX_JOBS_PER_WORKSPACE
            ):
                raise ApiError(429, "CAPACITY", "Job capacity reached.")
            selection = document.selection
            if revision != selection.revision:
                raise ApiError(
                    409, "REVISION_CONFLICT", "The selection revision has changed."
                )
            total = enabled_region_count(selection)
            identifier = uuid4()
            db.execute(
                """INSERT INTO vec_job (id,document_id,idempotency,selection,source_sha256,total)
                          VALUES (%s,%s,%s,%s,%s,%s)""",
                (
                    identifier,
                    document_id,
                    idempotency,
                    selection.model_dump_json(),
                    document.inspected.document.sha256,
                    total,
                ),
            )
            return self._job(db, key, identifier).view()

    def cancel(self, key: str, identifier: UUID) -> JobView:
        with self.database.connect() as db:
            db.execute(
                """UPDATE vec_job SET status='cancelled' FROM vec_document d
                          WHERE vec_job.document_id=d.id AND d.owner=%s AND vec_job.id=%s
                          AND status IN ('queued','running')""",
                (key, identifier),
            )
            job = self._job(db, key, identifier)
            if job.status == JobStatus.CANCELLED:
                db.execute(
                    "UPDATE vec_result SET asset=NULL WHERE job_id=%s", (identifier,)
                )
            return job.view()

    def delete(self, key: str, identifier: UUID) -> None:
        with self.database.connect() as db:
            if not db.execute(
                """DELETE FROM vec_job USING vec_document d WHERE vec_job.document_id=d.id
                              AND d.owner=%s AND vec_job.id=%s RETURNING vec_job.id""",
                (key, identifier),
            ).fetchone():
                raise _missing()

    def asset(self, key: str, identifier: UUID, region_id: UUID) -> bytes:
        with self.database.connect() as db:
            workspace_owner(db, key)
            row = db.execute(
                """SELECT asset FROM vec_result r JOIN vec_job j ON j.id=r.job_id
                JOIN vec_document d ON d.id=j.document_id WHERE j.id=%s AND d.owner=%s AND region_id=%s
                AND status IN ('completed','partial') AND asset IS NOT NULL""",
                (identifier, key, region_id),
            ).fetchone()
            if row is None:
                raise _missing()
            return bytes(row[0])

    def _deliverable(self, key: str, identifier: UUID) -> JobRecord:
        with self.database.connect() as db:
            job = self._job(db, key, identifier, with_assets=True)
            if job.status not in DELIVERABLE_STATUSES:
                raise _missing()
            return job

    def bundle(self, key: str, identifier: UUID) -> bytes:
        return bundle_bytes(self._deliverable(key, identifier), self.config)

    def pdf_assets(self, key: str, identifier: UUID) -> tuple[bytes, ...]:
        return tuple(self._deliverable(key, identifier).assets.values())

    def advance(self, key: str | None = None, identifier: UUID | None = None) -> bool:
        # This connection owns a transaction-level worker slot. Process death releases it.
        # Separate short transactions expose progress and let cancellation win during processing.
        with self.database.connect() as lease:
            acquired = lease.execute(
                "SELECT pg_try_advisory_xact_lock(438190, 3)"
            ).fetchone()
            if not acquired or not acquired[0]:
                return False
            with self.database.connect() as db:
                row = db.execute(
                    """
                    SELECT j.id,d.owner FROM vec_job j JOIN vec_document d ON j.document_id=d.id
                    JOIN vec_workspace w ON w.token=d.owner WHERE w.expires > now()
                    AND j.status IN ('queued','running') AND (%s::uuid IS NULL OR j.id=%s)
                    AND (%s::text IS NULL OR d.owner=%s) ORDER BY j.created LIMIT 1 FOR UPDATE OF j
                """,
                    (identifier, identifier, key, key),
                ).fetchone()
                if not row:
                    return False
                job_id, owner = row
                timing = db.execute(
                    """
                    UPDATE vec_job SET status='running',deadline=coalesce(deadline,now()+make_interval(secs => %s))
                    WHERE id=%s RETURNING extract(epoch FROM deadline-clock_timestamp())
                """,
                    (self.config.limits.max_document_seconds, job_id),
                ).fetchone()
                assert timing
                deadline = monotonic() + float(timing[0])
                job = self._job(db, owner, job_id)
                inspected = self.registry.load_document(
                    db, owner, job.document_id, artifacts=True
                ).inspected
            position = len(job.regions)
            region = [region for region in job.selection.regions if region.enabled][
                position
            ]
            processed = run_region(
                inspected, job.selection, region, self.config, deadline
            )
            # Commit through the slot-owning connection. If it died, this result cannot publish.
            row = lease.execute(
                """SELECT status FROM vec_job j JOIN vec_document d ON d.id=j.document_id
                JOIN vec_workspace w ON w.token=d.owner WHERE j.id=%s AND w.expires > clock_timestamp()
                FOR UPDATE OF j""",
                (job.id,),
            ).fetchone()
            if not row or JobStatus(row[0]) not in ACTIVE_STATUSES:
                return True
            job.record(region.id, processed)
            lease.execute(
                "INSERT INTO vec_result VALUES (%s,%s,%s,%s,%s)",
                (
                    job.id,
                    position,
                    region.id,
                    job.regions[-1].model_dump_json(),
                    job.assets.get(region.id),
                ),
            )
            if len(job.regions) == job.total:
                job.finish()
                lease.execute(
                    "UPDATE vec_job SET status=%s WHERE id=%s",
                    (job.status.value, job.id),
                )
            return True
