from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from rodi import mocks
from rodi.api.jobs import JobRegistry, fail_job, run_job
from rodi.contracts import Job, JobKind, JobState, Status, TreadResult


def _ok() -> TreadResult:
    return mocks.measure_tread([Path("x.jpg")], element_id="t1")


def _fallback(reason: str) -> TreadResult:
    return TreadResult.failed(element_id="t1", status=Status.ERROR, reason=reason, method="api")


def _noop(_result: object) -> bool:
    return True


def _recorder(seen: list[object]) -> Callable[[object], bool]:
    def record(result: object) -> bool:
        seen.append(result)
        return True

    return record


def _run(
    reg: JobRegistry,
    job: Job,
    work: Callable[[], Any],
    on_result: Callable[[Any], bool] = _noop,
    sem: threading.Semaphore | None = None,
) -> Job:
    run_job(
        reg,
        job.job_id,
        work=work,
        fallback=_fallback,
        on_result=on_result,
        semaphore=sem or threading.Semaphore(1),
    )
    out = reg.get(job.job_id)
    assert out is not None
    return out


def test_happy_path() -> None:
    reg = JobRegistry()
    job = reg.create(JobKind.TREAD, "insp1")
    seen: list[object] = []
    done = _run(reg, job, _ok, _recorder(seen))
    assert done.state is JobState.DONE and done.progress == 1.0
    assert done.result is not None and done.error is None and len(seen) == 1
    assert done.inspection_id == "insp1"


def test_work_raises_secret_not_leaked() -> None:
    reg = JobRegistry()
    job = reg.create(JobKind.TREAD)
    stored: list[object] = []

    def boom() -> TreadResult:
        raise RuntimeError("secret")

    done = _run(reg, job, boom, _recorder(stored))
    assert done.state is JobState.FAILED
    assert done.error is not None and done.error.code == "processing_failed"
    assert done.result is not None and done.result.status is Status.ERROR
    assert "secret" not in done.model_dump_json()
    assert len(stored) == 1


def test_wrong_return_type_fails() -> None:
    reg = JobRegistry()
    job = reg.create(JobKind.TREAD)
    done = _run(reg, job, lambda: {"a": 1})
    assert done.state is JobState.FAILED
    assert done.result is not None and done.result.status is Status.ERROR


def test_on_result_raises_store_failed_keeps_result() -> None:
    reg = JobRegistry()
    job = reg.create(JobKind.TREAD)

    def bad(_r: object) -> bool:
        raise OSError("disk")

    done = _run(reg, job, _ok, bad)
    assert done.state is JobState.FAILED
    assert done.error is not None and done.error.code == "store_failed"
    assert done.result is not None


def test_fallback_raises_still_never_raises() -> None:
    reg = JobRegistry()
    job = reg.create(JobKind.TREAD)

    def bad_fb(_r: str) -> TreadResult:
        raise ValueError("x")

    def boom() -> TreadResult:
        raise RuntimeError("y")

    run_job(reg, job.job_id, work=boom, fallback=bad_fb, on_result=_noop, semaphore=threading.Semaphore(1))
    done = reg.get(job.job_id)
    assert done is not None and done.state is JobState.FAILED and done.result is None


def test_unknown_job_id_does_not_raise() -> None:
    run_job(
        JobRegistry(), "nope", work=_ok, fallback=_fallback, on_result=_noop, semaphore=threading.Semaphore(1)
    )


def test_semaphore_limits_concurrency() -> None:
    reg = JobRegistry()
    sem = threading.Semaphore(1)
    running = 0
    peak = 0
    lock = threading.Lock()

    def work() -> TreadResult:
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        time.sleep(0.05)
        with lock:
            running -= 1
        return _ok()

    jobs = [reg.create(JobKind.TREAD) for _ in range(3)]
    threads = [threading.Thread(target=_run, args=(reg, j, work, _noop, sem)) for j in jobs]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak == 1
    for j in jobs:
        got = reg.get(j.job_id)
        assert got is not None and got.state is JobState.DONE


def test_eviction_keeps_unfinished_and_newest_finished() -> None:
    reg = JobRegistry(max_finished=2)
    jobs = [reg.create(JobKind.TREAD) for _ in range(4)]
    pending = reg.create(JobKind.TREAD)
    for j in jobs:
        _run(reg, j, _ok)
    assert reg.get(jobs[0].job_id) is None and reg.get(jobs[1].job_id) is None
    assert reg.get(jobs[2].job_id) is not None and reg.get(jobs[3].job_id) is not None
    got = reg.get(pending.job_id)
    assert got is not None and got.state is JobState.QUEUED


def test_job_is_not_done_while_result_is_being_stored() -> None:
    reg = JobRegistry()
    job = reg.create(JobKind.TREAD)
    states: list[JobState] = []

    def observe(_r: object) -> bool:
        current = reg.get(job.job_id)
        assert current is not None
        states.append(current.state)
        return True

    done = _run(reg, job, _ok, observe)
    assert states == [JobState.RUNNING] and done.state is JobState.DONE


def test_store_failure_never_shows_done() -> None:
    reg = JobRegistry()
    job = reg.create(JobKind.TREAD)
    seen: list[JobState] = []

    def bad(_r: object) -> bool:
        current = reg.get(job.job_id)
        assert current is not None
        seen.append(current.state)
        raise OSError("disk")

    done = _run(reg, job, _ok, bad)
    assert seen == [JobState.RUNNING] and done.state is JobState.FAILED


def test_ignored_result_finishes_done_with_superseded_error() -> None:
    reg = JobRegistry()
    job = reg.create(JobKind.TREAD)
    done = _run(reg, job, _ok, lambda _r: False)
    assert done.state is JobState.DONE and done.result is not None
    assert done.error is not None and done.error.code == "superseded"


def test_fail_job_sets_typed_error() -> None:
    reg = JobRegistry()
    job = reg.create(JobKind.TREAD)
    fail_job(reg, job.job_id, "store_failed", "nope")
    got = reg.get(job.job_id)
    assert got is not None and got.state is JobState.FAILED
    assert got.error is not None and got.error.code == "store_failed"
