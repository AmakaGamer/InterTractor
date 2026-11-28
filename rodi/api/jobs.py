"""In-memory job registry and a background runner that never raises (slot C).

Jobs live only in memory: after a server restart ``GET /jobs/{id}`` is a 404 and the app re-reads the inspection.
Nothing here logs plates, filenames or exception messages (only job id and exception type).
"""

from __future__ import annotations

import logging
import threading
import uuid
from collections import OrderedDict
from collections.abc import Callable

from rodi.api.errors import ApiProblem
from rodi.contracts import (
    ApiError,
    Job,
    JobKind,
    JobState,
    TreadResult,
    TyreCodeResult,
    WalkaroundResult,
)

logger = logging.getLogger(__name__)

# Finished jobs kept for polling; the app polls within seconds, so 500 is far more than needed.
MAX_FINISHED_JOBS = 500
# Default cap on queued + running jobs (guess; the app wires ``ApiSettings.max_pending_jobs``).
MAX_PENDING_JOBS = 50
PROCESSING_FAILED = "processing_failed"
STORE_FAILED = "store_failed"
SUPERSEDED = "superseded"
_RESULT_TYPES = (TyreCodeResult, TreadResult, WalkaroundResult)

JobResult = TyreCodeResult | TreadResult | WalkaroundResult


class JobRegistry:
    """Thread-safe dict of jobs; evicts the oldest finished jobs beyond ``max_finished``."""

    def __init__(self, max_finished: int = MAX_FINISHED_JOBS, max_pending: int = MAX_PENDING_JOBS) -> None:
        self._max_finished = max_finished
        self._max_pending = max_pending
        self._jobs: OrderedDict[str, Job] = OrderedDict()
        self._lock = threading.Lock()

    def create(self, kind: JobKind, inspection_id: str | None = None) -> Job:
        """Register a queued job. Raises ``ApiProblem`` 429 when too many jobs are unfinished."""
        job = Job(job_id=uuid.uuid4().hex, kind=kind, state=JobState.QUEUED, inspection_id=inspection_id)
        with self._lock:
            pending = sum(1 for j in self._jobs.values() if j.state in (JobState.QUEUED, JobState.RUNNING))
            if pending >= self._max_pending:
                raise ApiProblem(429, "too_many_jobs", "Too many jobs in progress, retry shortly")
            self._jobs[job.job_id] = job
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def set(self, job: Job) -> None:
        with self._lock:
            self._jobs[job.job_id] = job
            self._evict_locked()

    def _evict_locked(self) -> None:
        finished = [jid for jid, j in self._jobs.items() if j.state in (JobState.DONE, JobState.FAILED)]
        for jid in finished[: max(0, len(finished) - self._max_finished)]:
            del self._jobs[jid]


def _update(registry: JobRegistry, job_id: str, **changes: object) -> Job | None:
    job = registry.get(job_id)
    if job is None:
        return None
    updated = job.model_copy(update=changes)
    registry.set(updated)
    return updated


def _error(code: str, message: str) -> ApiError:
    return ApiError(code=code, message=message)


def run_job(
    registry: JobRegistry,
    job_id: str,
    *,
    work: Callable[[], JobResult],
    fallback: Callable[[str], JobResult],
    on_result: Callable[[JobResult], bool],
    semaphore: threading.Semaphore,
) -> None:
    """Run ``work`` and record the outcome on the job. Never raises.

    ``on_result`` stores the result and returns False if a newer writer made it obsolete (job ends DONE with a
    ``superseded`` error so the app re-reads the inspection).
    """
    try:
        _run(registry, job_id, work, fallback, on_result, semaphore)
    except Exception:  # last-resort guard: a background task must not die noisily
        logger.exception("run_job crashed unexpectedly job_id=%s", job_id)
        try:
            _update(
                registry,
                job_id,
                state=JobState.FAILED,
                error=_error(PROCESSING_FAILED, "Processing failed"),
            )
        except Exception:
            logger.error("could not record failure job_id=%s", job_id)


def _run(
    registry: JobRegistry,
    job_id: str,
    work: Callable[[], JobResult],
    fallback: Callable[[str], JobResult],
    on_result: Callable[[JobResult], bool],
    semaphore: threading.Semaphore,
) -> None:
    with semaphore:
        if _update(registry, job_id, state=JobState.RUNNING, progress=0.1) is None:
            logger.warning("job vanished before start job_id=%s", job_id)
            return
        try:
            result = work()
            if not isinstance(result, _RESULT_TYPES):
                raise TypeError(f"work returned {type(result).__name__}")
        except Exception as exc:
            logger.error("job work failed job_id=%s exc_type=%s", job_id, type(exc).__name__)
            _fail_with_fallback(registry, job_id, fallback, on_result)
            return
    try:
        applied = on_result(result)
    except Exception as exc:
        logger.error("on_result failed job_id=%s exc_type=%s", job_id, type(exc).__name__)
        _update(
            registry,
            job_id,
            state=JobState.FAILED,
            progress=1.0,
            result=result,
            error=_error(STORE_FAILED, "Could not store the result"),
        )
        return
    # State flips exactly once, after the result is stored: a poller never sees DONE for an unstored result.
    error = (
        None if applied else _error(SUPERSEDED, "A newer value replaced this result; re-read the inspection")
    )
    _update(registry, job_id, state=JobState.DONE, progress=1.0, result=result, error=error)


def fail_job(registry: JobRegistry, job_id: str, code: str, message: str) -> None:
    """Mark a job FAILED with a typed error (used when bookkeeping around the job breaks)."""
    _update(registry, job_id, state=JobState.FAILED, progress=1.0, error=_error(code, message))


def _fail_with_fallback(
    registry: JobRegistry,
    job_id: str,
    fallback: Callable[[str], JobResult],
    on_result: Callable[[JobResult], bool],
) -> None:
    result: JobResult | None
    try:
        result = fallback("Processing failed")
    except Exception as exc:
        logger.error("fallback failed job_id=%s exc_type=%s", job_id, type(exc).__name__)
        result = None
    if result is not None:
        try:
            on_result(result)
        except (
            Exception
        ) as exc:  # the job already fails with processing_failed; that stays the reported cause
            logger.error("on_result failed for fallback job_id=%s exc_type=%s", job_id, type(exc).__name__)
    _update(
        registry,
        job_id,
        state=JobState.FAILED,
        progress=1.0,
        error=_error(PROCESSING_FAILED, "Processing failed"),
        result=result,
    )
