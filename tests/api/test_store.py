from __future__ import annotations

import itertools
import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest

from rodi import mocks
from rodi.api import store as st
from rodi.api.manual import ManualTreadRequest, build_manual_tread
from rodi.contracts import ReviewDecision, TreadResult, TyrePosition

P = TyrePosition


@pytest.fixture
def store(tmp_path: Path) -> st.InspectionStore:
    counter = itertools.count(1)
    return st.InspectionStore(tmp_path / "insp", id_factory=lambda: f"t{next(counter):03d}")


def _tread(eid: str, pos: P) -> TreadResult:
    return mocks.measure_tread([Path("a.jpg")], element_id=eid, position=pos)


def _apply_tread(
    store: st.InspectionStore,
    iid: str,
    pos: P,
    value: TreadResult,
    job_id: str | None,
    action: st.HistoryAction = st.HistoryAction.JOB_RESULT,
) -> st.StoredInspection:
    return store.update(iid, lambda s: st.set_tyre_part(s, pos, "tread", value, job_id=job_id, action=action))


def test_round_trip_tread_and_walkaround(store: st.InspectionStore) -> None:
    iid = store.create().inspection_id
    tread = _tread("e1", P.FL)
    walk = mocks.analyse_walkaround(Path("v.mp4"), element_id="w1")
    store.update(iid, lambda s: st.claim_slot(s, "FL.tread", "j1"))
    store.update(iid, lambda s: st.claim_slot(s, st.WALKAROUND_SLOT, "j2"))
    _apply_tread(store, iid, P.FL, tread, "j1")
    store.update(
        iid,
        lambda s: st.set_walkaround(s, walk, job_id="j2", action=st.HistoryAction.JOB_RESULT),
    )
    got = store.get(iid).inspection
    assert got.tyres[0].tread == tread
    assert got.walkaround == walk


def test_concurrent_updates_no_lost_update(store: st.InspectionStore) -> None:
    iid = store.create().inspection_id
    positions = (P.FL, P.FR, P.RL, P.RR)
    for pos in positions:
        store.update(iid, lambda s, p=pos: st.claim_slot(s, f"{p.value}.tread", f"j-{p.value}"))
    threads = [
        threading.Thread(
            target=_apply_tread, args=(store, iid, pos, _tread(f"e-{pos.value}", pos), f"j-{pos.value}")
        )
        for pos in positions
        for _ in range(2)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    tyres = store.get(iid).inspection.tyres
    assert {t.position for t in tyres} == set(positions)
    assert all(t.tread is not None for t in tyres)


def test_late_job_ignored(store: st.InspectionStore) -> None:
    iid = store.create().inspection_id
    store.update(iid, lambda s: st.claim_slot(s, "FL.tread", "j1"))
    store.update(iid, lambda s: st.claim_slot(s, "FL.tread", "j2"))
    _apply_tread(store, iid, P.FL, _tread("new", P.FL), "j2")
    before = store.get(iid)
    _apply_tread(store, iid, P.FL, _tread("old", P.FL), "j1")
    assert store.get(iid) == before


def test_job_after_manual_ignored_and_previous_in_history(store: st.InspectionStore) -> None:
    iid = store.create().inspection_id
    store.update(iid, lambda s: st.claim_slot(s, "FL.tread", "j1"))
    first = _tread("auto", P.FL)
    _apply_tread(store, iid, P.FL, first, "j1")
    typed = build_manual_tread(
        ManualTreadRequest(inner_mm=5.0, centre_mm=5.5, outer_mm=5.2),
        element_id="man",
        position=P.FL,
        uncertainty_mm=0.1,
        now=datetime.now(UTC),
    )
    s = _apply_tread(store, iid, P.FL, typed, None, st.HistoryAction.MANUAL_EDIT)
    manual = s.inspection.tyres[0].tread
    assert manual == typed  # stored exactly as built by the server, never relabelled
    assert [h.action for h in s.history] == [st.HistoryAction.MANUAL_EDIT]
    assert s.history[0].previous == first
    again = _apply_tread(store, iid, P.FL, _tread("late", P.FL), "j1")
    assert again == s


def test_unclaimed_job_result_ignored(store: st.InspectionStore) -> None:
    iid = store.create().inspection_id
    s = _apply_tread(store, iid, P.FL, _tread("x", P.FL), "never-claimed")
    assert all(t.sidewall is None and t.tread is None for t in s.inspection.tyres)


@pytest.mark.parametrize("bad", ["../x", "a/b", "a.b", ".", "..", "", "a\\b", "x" * 65])
def test_malformed_ids_never_touch_disk(tmp_path: Path, bad: str) -> None:
    root = tmp_path / "insp"
    s = st.InspectionStore(root)
    with pytest.raises(st.InspectionNotFound):
        s.get(bad)
    with pytest.raises(st.InspectionNotFound):
        s.update(bad, lambda x: x)
    assert not root.exists()


def test_unknown_id_not_found(store: st.InspectionStore) -> None:
    with pytest.raises(st.InspectionNotFound):
        store.get("nope1")


def test_truncated_file_is_corrupt(store: st.InspectionStore, tmp_path: Path) -> None:
    iid = store.create().inspection_id
    path = tmp_path / "insp" / f"{iid}.json"
    path.write_text(path.read_text(encoding="utf-8")[:40], encoding="utf-8")
    with pytest.raises(st.StoreCorrupt):
        store.get(iid)
    with pytest.raises(st.StoreCorrupt):
        store.update(iid, lambda s: s)


def test_no_tmp_left_and_failed_fn_writes_nothing(store: st.InspectionStore, tmp_path: Path) -> None:
    iid = store.create().inspection_id
    store.update(iid, lambda s: st.claim_slot(s, "FL.tread", "j"))

    def boom(_: st.StoredInspection) -> st.StoredInspection:
        raise RuntimeError("x")

    with pytest.raises(RuntimeError):
        store.update(iid, boom)
    assert list((tmp_path / "insp").glob("*.tmp")) == []
    assert store.get(iid).slot_jobs == {"FL.tread": "j"}


def test_write_failure_is_typed(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")
    s = st.InspectionStore(blocker / "sub")  # root cannot be created under a file
    with pytest.raises(st.StoreWriteFailed):
        s.create()


def test_create_skips_colliding_id(tmp_path: Path) -> None:
    ids = iter(["same1", "same1", "other"])
    s = st.InspectionStore(tmp_path, id_factory=lambda: next(ids))
    assert s.create().inspection_id == "same1"
    assert s.create().inspection_id == "other"


def test_default_ids_valid_and_without_bad() -> None:
    for _ in range(200):
        i = st._random_id()
        assert st._ID_RE.fullmatch(i)
        assert not set("abd") & set(i)


def test_review_damage_and_missing(store: st.InspectionStore) -> None:
    iid = store.create().inspection_id
    with pytest.raises(st.DamageNotFound):
        store.update(iid, lambda s: st.review_damage(s, "d01", ReviewDecision.ACCEPTED, None))
    walk = mocks.analyse_walkaround(Path("v.mp4"), element_id="w1")
    store.update(iid, lambda s: st.claim_slot(s, st.WALKAROUND_SLOT, "j"))
    store.update(iid, lambda s: st.set_walkaround(s, walk, job_id="j", action=st.HistoryAction.JOB_RESULT))
    did = walk.damages[0].damage_id
    s = store.update(iid, lambda s: st.review_damage(s, did, ReviewDecision.REJECTED, "no"))
    assert s.inspection.walkaround is not None
    d = s.inspection.walkaround.damages[0]
    assert d.review is ReviewDecision.REJECTED
    assert d.review_note == "no"
    assert s.history[-1].action is st.HistoryAction.REVIEW
    assert s.history[-1].previous == walk.damages[0]
    with pytest.raises(st.DamageNotFound):
        store.update(iid, lambda s: st.review_damage(s, "zz", ReviewDecision.ACCEPTED, None))
    assert store.get(iid) == s


def test_create_seeds_four_empty_tyres_in_order(store: st.InspectionStore) -> None:
    created = store.create()
    assert [t.position for t in created.tyres] == [P.FL, P.FR, P.RL, P.RR]
    assert all(t.sidewall is None and t.tread is None for t in created.tyres)


def test_tyres_stay_sorted_when_a_spare_and_late_positions_are_written(store: st.InspectionStore) -> None:
    iid = store.create().inspection_id
    for pos in (P.SPARE, P.RR, P.FL):
        store.update(iid, lambda s, p=pos: st.claim_slot(s, f"{p.value}.tread", "j"))
        _apply_tread(store, iid, pos, _tread("e", pos), "j")
    assert [t.position for t in store.get(iid).inspection.tyres] == [P.FL, P.FR, P.RL, P.RR, P.SPARE]
